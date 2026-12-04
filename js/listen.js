(function (root) {
  'use strict';

  var CONFIG_KEY = 'sonaris-kv.listen-config.v1';
  var DATABASE_NAME = 'sonaris-kv-listen';
  var STORE_NAME = 'outbox';
  var errorMessage = '';
  var config = readConfig();
  var currentIdentity = null;
  var currentIdentityServer = null;
  var currentIdentityUsername = null;
  var verifiedConfigKey = null;
  var pendingCount = 0;
  var rejectedCount = 0;
  var listeners = [];
  var databasePromise = null;
  var flushPromise = null;

  function readConfig() {
    try {
      var serialized = root.localStorage.getItem(CONFIG_KEY);
      if (!serialized) return null;
      var saved = JSON.parse(serialized);
      if (!validEndpoint(saved && saved.endpoint) ||
          typeof saved.token !== 'string' || !saved.token) {
        throw new Error('La configuración guardada de Sonaris Listen no es válida.');
      }
      return { endpoint: saved.endpoint.replace(/\/+$/, ''), token: saved.token };
    } catch (error) {
      if (error && error.name === 'SecurityError') {
        errorMessage = 'El almacenamiento local no está disponible para Sonaris Listen.';
      } else if (error && error.message) {
        errorMessage = error.message;
      }
      return null;
    }
  }

  function validEndpoint(value) {
    if (typeof value !== 'string') return false;
    try {
      var parsed = new root.URL(value);
      return (parsed.protocol === 'https:' || parsed.protocol === 'http:') &&
        parsed.hostname && !parsed.username && !parsed.password &&
        !parsed.search && !parsed.hash;
    } catch (error) {
      return false;
    }
  }

  function identityKey(server, username) {
    var parsed = new root.URL(String(server || ''));
    var serverKey = parsed.protocol.toLowerCase() + '//' + parsed.host.toLowerCase() +
      parsed.pathname.replace(/\/+$/, '');
    return serverKey + '\n' + String(username || '').trim();
  }

  function emitStatus() {
    var status = getStatus();
    listeners.slice().forEach(function (listener) { listener(status); });
  }

  function getStatus() {
    return {
      configured: Boolean(config),
      pending: pendingCount,
      rejected: rejectedCount,
      error: errorMessage
    };
  }

  function updateCounts(records) {
    var own = records.filter(function (record) {
      return currentIdentity && record.identity === currentIdentity;
    });
    rejectedCount = own.filter(function (record) { return record.rejected; }).length;
    pendingCount = own.length - rejectedCount;
  }

  function openDatabase() {
    if (databasePromise) return databasePromise;
    if (!root.indexedDB) {
      return Promise.reject(new Error('Este dispositivo no ofrece IndexedDB para la cola pendiente.'));
    }
    databasePromise = new Promise(function (resolve, reject) {
      var request = root.indexedDB.open(DATABASE_NAME, 1);
      request.onupgradeneeded = function () {
        var database = request.result;
        if (!database.objectStoreNames.contains(STORE_NAME)) {
          database.createObjectStore(STORE_NAME, { keyPath: 'event_id' });
        }
      };
      request.onsuccess = function () { resolve(request.result); };
      request.onerror = function () {
        databasePromise = null;
        reject(request.error || new Error('No se pudo abrir la cola persistente de escuchas.'));
      };
      request.onblocked = function () {
        databasePromise = null;
        reject(new Error('La base local de escuchas está bloqueada por otra sesión de Sonaris.'));
      };
    });
    return databasePromise;
  }

  function listPending() {
    return openDatabase().then(function (database) {
      return new Promise(function (resolve, reject) {
        var transaction = database.transaction(STORE_NAME, 'readonly');
        var request = transaction.objectStore(STORE_NAME).openCursor();
        var records = [];
        request.onsuccess = function () {
          var cursor = request.result;
          if (!cursor) return resolve(records);
          records.push(cursor.value);
          cursor.continue();
        };
        request.onerror = function () {
          reject(request.error || new Error('No se pudo leer la cola de escuchas.'));
        };
      });
    });
  }

  function putPending(record) {
    return openDatabase().then(function (database) {
      return new Promise(function (resolve, reject) {
        var transaction = database.transaction(STORE_NAME, 'readwrite');
        transaction.objectStore(STORE_NAME).put(record);
        transaction.oncomplete = resolve;
        transaction.onerror = function () {
          reject(transaction.error || new Error('No se pudo guardar la escucha pendiente.'));
        };
        transaction.onabort = function () {
          reject(transaction.error || new Error('Se canceló el guardado de la escucha pendiente.'));
        };
      });
    });
  }

  function removePending(eventId) {
    return openDatabase().then(function (database) {
      return new Promise(function (resolve, reject) {
        var transaction = database.transaction(STORE_NAME, 'readwrite');
        transaction.objectStore(STORE_NAME).delete(eventId);
        transaction.oncomplete = resolve;
        transaction.onerror = function () {
          reject(transaction.error || new Error('No se pudo confirmar la escucha sincronizada.'));
        };
        transaction.onabort = function () {
          reject(transaction.error || new Error('Se canceló la confirmación de la escucha.'));
        };
      });
    });
  }

  function apiRequest(targetConfig, path, body) {
    if (!targetConfig) return Promise.reject(new Error('Configura primero la API de Sonaris Listen.'));
    var options = {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: 'Bearer ' + targetConfig.token }
    };
    if (body) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    return root.fetch(targetConfig.endpoint + path, options).then(function (response) {
      if (!response.ok) {
        var error = new Error('La API de Sonaris Listen respondió con HTTP ' + response.status + '.');
        error.status = response.status;
        throw error;
      }
      return response.json();
    });
  }

  function verifyIdentity(targetConfig) {
    var key = identityKey(targetConfig.endpoint, targetConfig.token);
    if (verifiedConfigKey === key) return Promise.resolve();
    return apiRequest(targetConfig, '/api/v1/me').then(function (account) {
      if (currentIdentity &&
          identityKey(account.navidrome_server, account.navidrome_username) !== currentIdentity) {
        throw new Error('El token de Listen pertenece a otra identidad de Navidrome.');
      }
      verifiedConfigKey = key;
    });
  }

  function flush() {
    if (flushPromise) return flushPromise;
    if (!currentIdentity) {
      pendingCount = 0;
      rejectedCount = 0;
      emitStatus();
      return Promise.resolve(getStatus());
    }

    flushPromise = listPending().then(function (records) {
      updateCounts(records);
      emitStatus();
      if (!config) return getStatus();
      var chain = Promise.resolve();
      records.forEach(function (record) {
        chain = chain.then(function () {
          var targetConfig = config;
          if (!targetConfig || record.rejected || record.identity !== currentIdentity) return;
          return verifyIdentity(targetConfig).then(function () {
            return apiRequest(targetConfig, '/api/v1/scrobbles', record.event).then(function () {
              return removePending(record.event_id);
            }, function (error) {
              // El servidor nunca aceptará este evento: se aparta sin borrarlo
              // para que no bloquee a los siguientes.
              if (error.status !== 400 && error.status !== 413 && error.status !== 422) throw error;
              record.rejected = error.status;
              return putPending(record);
            });
          });
        });
      });
      return chain.then(listPending).then(function (remaining) {
        updateCounts(remaining);
        errorMessage = '';
        emitStatus();
        return getStatus();
      });
    }).catch(function (error) {
      errorMessage = error.message || 'No se pudieron sincronizar las escuchas pendientes.';
      return listPending().then(function (records) {
        updateCounts(records);
        emitStatus();
        return getStatus();
      }).catch(function (storageError) {
        errorMessage += ' ' + (storageError.message || 'No se pudo actualizar el estado de la cola.');
        emitStatus();
        return getStatus();
      });
    }).then(function (status) {
      flushPromise = null;
      return status;
    });
    return flushPromise;
  }

  function retryRejected() {
    return listPending().then(function (records) {
      return records.reduce(function (chain, record) {
        if (!record.rejected || record.identity !== currentIdentity) return chain;
        delete record.rejected;
        return chain.then(function () { return putPending(record); });
      }, Promise.resolve());
    }).catch(function () {
      // Un fallo de la cola local no invalida la conexión; flush lo deja en el estado.
    }).then(flush);
  }

  function forget() {
    try {
      root.localStorage.removeItem(CONFIG_KEY);
    } catch (error) {
      return error;
    }
    config = null;
    verifiedConfigKey = null;
    errorMessage = '';
    emitStatus();
    return null;
  }

  function configure(endpoint, token, persist) {
    endpoint = String(endpoint || '').trim().replace(/\/+$/, '');
    token = String(token || '').trim();
    if (!validEndpoint(endpoint)) {
      return Promise.reject(new Error('Escribe una URL HTTP(S) válida para Sonaris Listen.'));
    }
    if (!token) return Promise.reject(new Error('El token de Sonaris Listen es obligatorio.'));
    var nextConfig = { endpoint: endpoint, token: token };
    return apiRequest(nextConfig, '/api/v1/me').then(function (account) {
      if (currentIdentity &&
          identityKey(account.navidrome_server, account.navidrome_username) !== currentIdentity) {
        throw new Error('El token de Listen pertenece a otra identidad de Navidrome.');
      }
      if (persist) {
        try {
          root.localStorage.setItem(CONFIG_KEY, JSON.stringify(nextConfig));
        } catch (error) {
          throw new Error('No se pudo guardar el token en este dispositivo: ' + error.message);
        }
      } else {
        try {
          root.localStorage.removeItem(CONFIG_KEY);
        } catch (error) {
          throw new Error('No se pudo borrar el token guardado: ' + error.message);
        }
      }
      config = nextConfig;
      verifiedConfigKey = identityKey(config.endpoint, config.token);
      errorMessage = '';
      emitStatus();
      return flush().then(retryRejected);
    });
  }

  function register(endpoint, inviteCode, persist) {
    endpoint = String(endpoint || '').trim().replace(/\/+$/, '');
    inviteCode = String(inviteCode || '').trim();
    if (!validEndpoint(endpoint)) {
      return Promise.reject(new Error('Escribe una URL HTTPS válida para Sonaris Listen.'));
    }
    if (new root.URL(endpoint).protocol !== 'https:') {
      return Promise.reject(new Error('El registro global requiere una API HTTPS.'));
    }
    if (!inviteCode) {
      return Promise.reject(new Error('Escribe el código de invitación.'));
    }
    if (!currentIdentityServer || !currentIdentityUsername) {
      return Promise.reject(new Error('Inicia sesión en Navidrome antes de crear tu cuenta Listen.'));
    }
    return root.fetch(endpoint + '/api/v1/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        invite_code: inviteCode,
        navidrome_server: currentIdentityServer,
        navidrome_username: currentIdentityUsername,
        label: 'Sonaris KV'
      })
    }).then(function (response) {
      if (response.ok) return response.json();
      return response.json().then(function (body) {
        var detail = body && typeof body.detail === 'string' ? body.detail : '';
        throw new Error(detail || 'La API respondió con HTTP ' + response.status + '.');
      }, function () {
        throw new Error('La API respondió con HTTP ' + response.status + '.');
      });
    }).then(function (registration) {
      if (!registration || typeof registration.token !== 'string' || !registration.token) {
        throw new Error('La API no devolvió un token de Sonaris Listen válido.');
      }
      return configure(endpoint, registration.token, persist).then(function (status) {
        return { token: registration.token, userId: registration.user_id, status: status };
      }, function (error) {
        error.registrationToken = registration.token;
        error.registrationUserId = registration.user_id;
        throw error;
      });
    });
  }

  function setIdentity(server, username) {
    currentIdentityServer = server ? String(server).trim() : null;
    currentIdentityUsername = username ? String(username).trim() : null;
    currentIdentity = server && username ? identityKey(server, username) : null;
    verifiedConfigKey = null;
    if (config && currentIdentity) {
      return verifyIdentity(config).then(function () {
        return flush();
      }).catch(function (error) {
        errorMessage = error.message || 'No se pudo validar la identidad de Sonaris Listen.';
        emitStatus();
        return getStatus();
      });
    }
    return flush();
  }

  function submit(event) {
    if (!event || !event.event_id || !currentIdentity) {
      return Promise.reject(new Error('No se puede guardar una escucha sin una sesión de usuario activa.'));
    }
    return putPending({
      event_id: event.event_id,
      identity: currentIdentity,
      event: event,
      queued_at: new Date().toISOString()
    }).then(function () {
      pendingCount += 1;
      errorMessage = '';
      emitStatus();
      return flush();
    });
  }

  function request(path) {
    if (!config) return Promise.reject(new Error('Configura primero la API de Sonaris Listen.'));
    return verifyIdentity(config).then(function () { return apiRequest(config, path); });
  }

  function query(path, parameters) {
    var queryParameters = {};
    Object.keys(parameters || {}).forEach(function (key) {
      if (parameters[key] !== undefined && parameters[key] !== null && parameters[key] !== '') {
        queryParameters[key] = parameters[key];
      }
    });
    var queryString = new root.URLSearchParams(queryParameters).toString();
    return request(path + (queryString ? '?' + queryString : ''));
  }

  function setStatusListener(listener) {
    if (typeof listener !== 'function') return function () {};
    listeners.push(listener);
    listener(getStatus());
    return function () {
      listeners = listeners.filter(function (candidate) { return candidate !== listener; });
    };
  }

  if (root.addEventListener) {
    root.addEventListener('online', function () { flush(); });
    root.addEventListener('focus', function () { flush(); });
  }
  if (root.setInterval) root.setInterval(function () { flush(); }, 30000);

  root.SonarisListen = {
    configure: configure,
    register: register,
    setIdentity: setIdentity,
    submit: submit,
    flush: flush,
    forget: forget,
    isConfigured: function () { return Boolean(config); },
    getEndpoint: function () { return config ? config.endpoint : ''; },
    getStatus: getStatus,
    onStatus: setStatusListener,
    getHistory: function (period, before, limit, cursor) {
      return query('/api/v1/me/history', {
        period: period || 'all_time',
        before: before,
        limit: limit || 50,
        cursor: cursor
      });
    },
    getStats: function (period) {
      return query('/api/v1/me/stats', { period: period || 'all_time' });
    },
    getTop: function (kind, period, limit) {
      return query('/api/v1/me/top/' + encodeURIComponent(kind), {
        period: period || 'all_time',
        limit: limit || 10
      });
    },
    getActivity: function (limit) {
      return query('/api/v1/me/activity', { limit: limit || 20 });
    },
    getWrapped: function (year) {
      return request('/api/v1/me/wrapped/' + encodeURIComponent(year));
    }
  };
  listPending().then(function (records) {
    updateCounts(records);
    emitStatus();
    flush();
  }).catch(function (error) {
    errorMessage = error.message || 'No se pudo abrir la cola persistente de escuchas.';
    emitStatus();
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);
