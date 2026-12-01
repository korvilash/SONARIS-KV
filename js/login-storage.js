(function (root) {
  'use strict';

  var STORAGE_KEY = 'sonaris-kv.remembered-login.v1';

  function normalizeServerUrl(value) {
    if (typeof value !== 'string' || !/^https?:\/\//i.test(value)) return null;
    try {
      var parsed = new root.URL(value);
      if (!parsed.hostname || (parsed.protocol !== 'http:' && parsed.protocol !== 'https:')) return null;
      return value.replace(/\/+$/, '');
    } catch (error) {
      return null;
    }
  }

  function clear() {
    try {
      root.localStorage.removeItem(STORAGE_KEY);
      return null;
    } catch (error) {
      return error;
    }
  }

  function read() {
    var serialized;
    try {
      serialized = root.localStorage.getItem(STORAGE_KEY);
    } catch (error) {
      return { credentials: null, error: error };
    }
    if (!serialized) return { credentials: null, error: null };

    var credentials;
    try {
      credentials = JSON.parse(serialized);
    } catch (error) {
      return { credentials: null, error: clear() || error };
    }
    var serverUrl = credentials && normalizeServerUrl(credentials.serverUrl);
    if (!credentials || !serverUrl ||
        typeof credentials.username !== 'string' || !credentials.username ||
        typeof credentials.password !== 'string' || !credentials.password) {
      return { credentials: null, error: clear() };
    }
    return {
      credentials: {
        serverUrl: serverUrl,
        username: credentials.username,
        password: credentials.password
      },
      error: null
    };
  }

  function save(credentials) {
    var serverUrl = credentials && normalizeServerUrl(credentials.serverUrl);
    if (!credentials || !serverUrl ||
        typeof credentials.username !== 'string' || !credentials.username ||
        typeof credentials.password !== 'string' || !credentials.password) {
      return new Error('No se puede guardar una sesión con datos incompletos.');
    }
    try {
      root.localStorage.setItem(STORAGE_KEY, JSON.stringify({
        serverUrl: serverUrl,
        username: credentials.username,
        password: credentials.password
      }));
      return null;
    } catch (error) {
      return error;
    }
  }

  root.SonarisLoginStorage = { read: read, save: save, clear: clear };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = root.SonarisLoginStorage;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
