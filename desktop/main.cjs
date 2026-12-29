'use strict';

const http = require('node:http');
const path = require('node:path');
const fs = require('node:fs');
const { app, BrowserWindow, dialog, ipcMain, safeStorage, shell } = require('electron');

const contentTypes = {
  '.css': 'text/css; charset=utf-8',
  '.html': 'text/html; charset=utf-8',
  '.jpeg': 'image/jpeg',
  '.jpg': 'image/jpeg',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.webp': 'image/webp'
};

const root = app.getAppPath();
let server;

function serveFile(request, response) {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' }).end();
    return;
  }

  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
  } catch {
    response.writeHead(400).end();
    return;
  }
  // fs rechaza el byte nulo lanzando una excepción que tumbaría el proceso principal.
  if (pathname.includes('\0')) {
    response.writeHead(400).end();
    return;
  }

  const filePath = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
  if (filePath !== root && !filePath.startsWith(`${root}${path.sep}`)) {
    response.writeHead(404).end();
    return;
  }

  fs.stat(filePath, (statError, stats) => {
    if (statError || !stats.isFile()) {
      response.writeHead(404).end();
      return;
    }

    response.writeHead(200, {
      'Content-Length': stats.size,
      'Content-Type': contentTypes[path.extname(filePath).toLowerCase()] || 'application/octet-stream',
      'X-Content-Type-Options': 'nosniff'
    });

    if (request.method === 'HEAD') {
      response.end();
    } else {
      fs.createReadStream(filePath).pipe(response);
    }
  });
}

// Cifrado ligado al usuario de Windows (DPAPI), solo para la propia página.
function handleSecrets(appUrl) {
  const handle = (channel, transform) => ipcMain.handle(channel, (event, value) => {
    if (new URL(event.senderFrame.url).origin !== new URL(appUrl).origin) {
      throw new Error('Origen no permitido.');
    }
    if (!safeStorage.isEncryptionAvailable()) throw new Error('El cifrado no está disponible.');
    return transform(String(value));
  });
  handle('secrets:encrypt', (text) => safeStorage.encryptString(text).toString('base64'));
  handle('secrets:decrypt', (data) => safeStorage.decryptString(Buffer.from(data, 'base64')));
}

async function startApp() {
  server = http.createServer(serveFile);
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(38765, '127.0.0.1', resolve);
  });

  const address = server.address();
  const appUrl = `http://127.0.0.1:${address.port}/`;
  handleSecrets(appUrl);
  const window = new BrowserWindow({
    icon: path.join(__dirname, '..', 'assets', 'sonaris.ico'),
    width: 1440,
    height: 900,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: '#111111',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.cjs'),
      // Minimizada u oculta debe seguir publicando presencia, Ritmo y escuchas.
      backgroundThrottling: false
    }
  });

  window.webContents.on('will-navigate', (event, url) => {
    if (new URL(url).origin !== new URL(appUrl).origin) event.preventDefault();
  });
  window.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\/music\.youtube\.com\//i.test(url) && new URL(url).origin === 'https://music.youtube.com') {
      shell.openExternal(url).catch(() => {});
    }
    return { action: 'deny' };
  });
  await window.loadURL(appUrl);
}

// El puerto local es fijo (de él depende lo guardado y el CORS): una segunda
// instancia solo trae al frente la ventana abierta.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const [window] = BrowserWindow.getAllWindows();
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.focus();
  });
  app.whenReady().then(startApp).catch((error) => {
    console.error('No se pudo iniciar Sonaris-KV:', error);
    const message = error.code === 'EADDRINUSE'
      ? 'El puerto local 38765 está en uso. Cierra la otra copia de Sonaris-KV y vuelve a abrirla.'
      : error.message;
    dialog.showErrorBox('No se pudo iniciar Sonaris-KV', message);
    app.quit();
  });
}

app.on('window-all-closed', () => app.quit());
app.on('before-quit', () => {
  if (server) server.close();
});
