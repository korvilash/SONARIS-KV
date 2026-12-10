# AGENTS.md

Guía para agentes que trabajen en Sonaris-KV. El detalle funcional está en
[`README.md`](./README.md) y el del servicio de historial en
[`listen-server/README.md`](./listen-server/README.md).

## Qué es

Cliente de música para Navidrome (API Subsonic/OpenSubsonic) para escritorio
Windows (Electron), con ratón y teclado. El soporte para TV Samsung (Tizen) se
abandonó: no añadir código ni alternativas para televisores.
Aparte, `listen-server/` es un backend propio (Python + SQLite) para el
historial de escuchas.

## Mapa

| Ruta | Contenido |
| --- | --- |
| `index.html`, `styles.css` | Todo el marcado y los estilos |
| `wrapped-show.css` | Estilos de las historias del Wrapped, común a todos los clientes (clases `wx-`) |
| `js/app.js` | UI: vistas, renderizado, navegación, teclado (fichero muy grande) |
| `js/player.js` | Reproducción (`<audio>`), cola, scrobble, letras (`SonarisKVPlayer`) |
| `js/subsonic-api.js` | Cliente Subsonic con MD5 propio (`SubsonicApi`) |
| `js/lyrics.js` | Letras: LRCLIB, Navidrome y Netease (`SonarisKVLyrics`) |
| `js/listen.js` | Cliente de Sonaris Listen y outbox persistente (`SonarisListen`) |
| `js/listen-view.js` | Vistas Listen y Wrapped (`SonarisListenView`) |
| `js/wrapped-admin.js` | Controles del administrador del Wrapped (`SonarisWrappedAdmin`) |
| `js/wrapped-card.js` | Imagen vertical y cuadrada para compartir el año (`SonarisWrappedCard`) |
| `js/wrapped-stories.js` | Historias a pantalla completa del Wrapped (`SonarisWrappedStories`) |
| `js/playlists-view.js` | Pestañas y filtro de la sección Listas (`SonarisPlaylistsView`) |
| `js/search-view.js` | Búsquedas recientes (`SonarisSearchView`) |
| `js/section-memory.js` | Lo que queda abierto en cada sección (`SonarisSectionMemory`) |
| `js/tabs-reveal.js` | Barra de secciones al desplazarse (`SonarisTabsReveal`) |
| `js/ritmo.js` | Escucha compartida (`SonarisKVRitmo`) |
| `js/social.js` | Perfiles y amigos (`SonarisKVSocial`) |
| `js/login-storage.js` | Recordar servidor y usuario (`SonarisLoginStorage`) |
| `desktop/main.cjs` | Electron: servidor estático en `127.0.0.1:38765` |
| `tests/` | Tests JS con `node:test` |
| `listen-server/` | API (`app/`), scripts Termux, tests unittest |

## Comandos

```sh
npm install
npm test                  # node --test
npm run start:desktop
npm run package:windows   # releases/*.exe
npm run gallery:sync      # regenera assets/login-gallery/manifest.json
py -m http.server 8000    # probar en navegador
```

Servidor, desde `listen-server/`:

```sh
python -m unittest
python -m app.cli pair   # código para conectar un dispositivo
python run.py
```

## Convenciones del frontend

- `app.js` se está dividiendo por vistas (`*-view.js`); no añadirle vistas nuevas.
- Sin bundler, transpilador ni dependencias en tiempo de ejecución. Los scripts
  se cargan con `<script>` en `index.html` y **el orden importa**.
- `js/` usa sintaxis ES5 (`var`, `function`, promesas); mantener el estilo.
- Cada módulo es un IIFE que expone un global. Varios exportan además con
  `module.exports` para los tests.
- Los tests cargan los módulos con dobles de DOM y APIs (algunos con `vm`). Si
  un módulo pasa a usar una API o un elemento nuevo, actualizar el doble.
- Al cambiar un `.js` o `styles.css`, subir su `?v=N` en `index.html`.
- Mantener el uso con teclado: foco visible y Escape para cerrar o volver.
- Un fichero nuevo fuera de `js/` o `assets/` debe añadirse a `build.files` en
  `package.json`. Un tipo de fichero nuevo, a
  `contentTypes` en `desktop/main.cjs`.
- Textos de interfaz, mensajes de error y documentación en español.
- Commits en inglés los recientes; los anteriores mezclan inglés y español.

## Convenciones de listen-server

- Solo biblioteca estándar (Python 3.9+): en Termux no debe hacer falta pip ni
  compilar nada.
- Todo cambio de esquema es una entrada nueva al final de `MIGRATIONS` en
  `app/db.py`. La tabla `alembic_version` y el formato de fechas vienen de las
  bases ya desplegadas.
- `app/db.py` reconoce el esquema inicial sin versionar; no romper esa ruta.
- Un código `pair` puede añadir un dispositivo a una cuenta existente; una
  invitación nunca. No mezclarlos.
- El usuario se deduce siempre del token; nunca aceptar `user_id` del cliente
  en las rutas de la API.
- Solo se guardan hashes de tokens e invitaciones.
- El umbral de escucha es `min(50% de la duración, 240 s)`; cliente y servidor
  deben coincidir.
- Las pistas de más de 20 min (1200 s) no se guardan ni cuentan en Listen:
  `MAX_SONG_SECONDS` en el servidor y el mismo corte en `js/player.js`.
- Los scripts de `termux/` son `sh` para Android; mantener finales de línea LF.

## Privacidad y seguridad (no relajar)

- La contraseña de Navidrome solo se persiste si el usuario activa «Guardar
  credenciales», y siempre cifrada con `safeStorage` (`desktop/preload.cjs`);
  en navegador no se guarda. Nunca en claro, ni se envía a Sonaris Listen o a
  servicios de letras. Para entrar en Listen sin
  código se envía una prueba Subsonic (sal y `md5`), que Listen no guarda y solo
  reenvía a un Navidrome fijado en el servidor (variable o cuentas admin), nunca
  a una dirección elegida por el cliente. Mantener HTTPS fuera de la red local.
- El token de Listen solo se guarda en el dispositivo si el usuario lo elige.
- Social y Ritmo viven en Sonaris Listen (`app/social.py`, `app/ritmo.py`); no
  crear playlists de Navidrome para transportar datos. Social: nicks únicos,
  amistad solo si la piden ambos y canción actual visible solo para amigos.
  Ritmo: salas en memoria, solo el anfitrión las modifica. Las playlists internas
  antiguas (`__sonaris_ritmo_v1_`, `__sonaris_social_v1_profile__`) se ocultan y
  cada cliente borra las suyas. Cambiar un formato afecta a clientes desplegados.
- La búsqueda automática de Listen solo prueba el mismo equipo que Navidrome.
- Nunca versionar claves, tokens o bases de datos.

## Al publicar una versión

- Subir la versión a la vez en `package.json`, `package-lock.json`
  y el nombre del ejecutable citado en el README.
