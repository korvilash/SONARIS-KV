(function (root) {
  'use strict';

  var STORAGE_KEY = 'sonaris-kv.remembered-login.v2';
  var LEGACY_STORAGE_KEY = 'sonaris-kv.remembered-login.v1';

  function normalizeServerUrl(value) {
    if (typeof value !== 'string' || !/^https?:\/\//i.test(value)) return null;
    try {
      var parsed = new root.URL(value);
      if (!parsed.hostname || (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
          parsed.username || parsed.password || parsed.search || parsed.hash) return null;
      return value.replace(/\/+$/, '');
    } catch (error) {
      return null;
    }
  }

  function clearLegacy() {
    try {
      root.localStorage.removeItem(LEGACY_STORAGE_KEY);
      return null;
    } catch (error) {
      return error;
    }
  }

  function clear() {
    try {
      root.localStorage.removeItem(STORAGE_KEY);
      root.localStorage.removeItem(LEGACY_STORAGE_KEY);
      return null;
    } catch (error) {
      return error;
    }
  }

  function read() {
    var serialized;
    try {
      serialized = root.localStorage.getItem(STORAGE_KEY);
      if (!serialized) {
        var legacy = root.localStorage.getItem(LEGACY_STORAGE_KEY);
        if (legacy) {
          var oldCredentials = JSON.parse(legacy);
          var oldServerUrl = oldCredentials && normalizeServerUrl(oldCredentials.serverUrl);
          if (oldServerUrl && typeof oldCredentials.username === 'string' && oldCredentials.username) {
            root.localStorage.setItem(STORAGE_KEY, JSON.stringify({
              serverUrl: oldServerUrl,
              username: oldCredentials.username
            }));
            root.localStorage.removeItem(LEGACY_STORAGE_KEY);
            return {
              credentials: { serverUrl: oldServerUrl, username: oldCredentials.username },
              error: null
            };
          }
          root.localStorage.removeItem(LEGACY_STORAGE_KEY);
        }
      } else {
        root.localStorage.removeItem(LEGACY_STORAGE_KEY);
      }
    } catch (error) {
      return { credentials: null, error: clearLegacy() || error };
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
        typeof credentials.username !== 'string' || !credentials.username) {
      return { credentials: null, error: clear() };
    }
    return {
      credentials: {
        serverUrl: serverUrl,
        username: credentials.username
      },
      error: null
    };
  }

  function save(credentials) {
    var serverUrl = credentials && normalizeServerUrl(credentials.serverUrl);
    if (!credentials || !serverUrl ||
        typeof credentials.username !== 'string' || !credentials.username) {
      return new Error('No se puede guardar una sesión con datos incompletos.');
    }
    try {
      root.localStorage.setItem(STORAGE_KEY, JSON.stringify({
        serverUrl: serverUrl,
        username: credentials.username
      }));
      root.localStorage.removeItem(LEGACY_STORAGE_KEY);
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
