'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('SonarisSecrets', {
  encrypt: (text) => ipcRenderer.invoke('secrets:encrypt', text),
  decrypt: (data) => ipcRenderer.invoke('secrets:decrypt', data)
});
