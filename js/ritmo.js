(function (root) {
  'use strict';

  var SESSION_PREFIX = '__sonaris_ritmo_v1_';
  var STATE_VERSION = 1;
  var STATE_PROTOCOL = 'sonaris-ritmo';
  var STATE_LIMIT = 4096;
  var PLAY_QUEUE_LIMIT = 30;
  var SUGGESTION_LIMIT = 64;
  var INVITE_LIMIT = 100;
  var HOST_TICK_MS = 2500;
  var GUEST_TICK_MS = 2500;
  var HEARTBEAT_MS = 10000;
  var INVITE_POLL_MS = 15000;
  var PARTICIPANT_TTL_MS = 30000;
  var HOST_TTL_MS = 5 * 60 * 1000;

  function sessionPlaylistName(roomId) {
    return SESSION_PREFIX + roomId + '__';
  }

  function outboxPlaylistName(roomId, username) {
    return SESSION_PREFIX + roomId + '_from_' + username + '__';
  }

  function isSessionPlaylistName(name) {
    return typeof name === 'string' && /^__sonaris_ritmo_v1_[a-f0-9]{8}__$/.test(name);
  }

  function parseOutboxName(name, roomId) {
    var prefix = SESSION_PREFIX + roomId + '_from_';
    if (name.indexOf(prefix) !== 0 || name.slice(-2) !== '__') return null;
    return name.slice(prefix.length, -2) || null;
  }

  function parseState(value) {
    var state = value;
    if (typeof value === 'string') {
      try { state = JSON.parse(value); } catch (error) { return null; }
    }
    if (!state || typeof state !== 'object' || state.protocol !== STATE_PROTOCOL ||
        state.version !== STATE_VERSION ||
        typeof state.roomId !== 'string' || typeof state.host !== 'string' ||
        typeof state.name !== 'string' || typeof state.started !== 'number' ||
        typeof state.maxUsers !== 'number' || typeof state.isPlaying !== 'boolean' ||
        typeof state.positionMs !== 'number' || typeof state.positionAt !== 'number' ||
        !Array.isArray(state.queue) || !Array.isArray(state.participants) ||
        !Array.isArray(state.kicked)) {
      return null;
    }
    if (state.currentTrack !== null && typeof state.currentTrack !== 'object') return null;
    if (!Array.isArray(state.playQueue)) state.playQueue = [];
    if (!Array.isArray(state.invited)) state.invited = [];
    if (!Array.isArray(state.rejected)) state.rejected = [];
    if (!state.invitedAt || typeof state.invitedAt !== 'object') state.invitedAt = {};
    if (!Array.isArray(state.playlistIds)) state.playlistIds = [];
    if (typeof state.hadParticipants !== 'boolean') {
      state.hadParticipants = state.participants.length > 0;
    }
    if (state.queueMode !== 'open' && state.queueMode !== 'requests') state.queueMode = 'requests';
    return state;
  }

  function isInternalPlaylist(name) {
    return typeof name === 'string' && name.indexOf(SESSION_PREFIX) === 0;
  }

  function isSocialProfilePlaylist(playlist) {
    return playlist && typeof playlist.name === 'string' &&
      playlist.name.indexOf('__sonaris_social_v1_profile__') === 0;
  }

  function makeInitialState(roomId, host, name) {
    var now = Date.now();
    return {
      protocol: STATE_PROTOCOL,
      version: STATE_VERSION,
      roomId: roomId,
      host: host,
      name: name,
      started: now,
      maxUsers: 10,
      currentTrack: null,
      isPlaying: false,
      positionMs: 0,
      positionAt: now,
      queueMode: 'requests',
      queue: [],
      playQueue: [],
      invited: [],
      rejected: [],
      invitedAt: {},
      playlistIds: [],
      participants: [],
      hadParticipants: false,
      kicked: []
    };
  }

  function serializeOutboxMeta(roomId, user, timestamp, rejected, requests) {
    var meta = {
      protocol: STATE_PROTOCOL,
      version: STATE_VERSION,
      roomId: roomId,
      user: user,
      ts: timestamp
    };
    if (rejected) meta.rejected = true;
    if (Array.isArray(requests) && requests.length) meta.requests = requests;
    return JSON.stringify(meta);
  }

  function parseOutboxMeta(value, roomId, user) {
    var meta = value;
    if (typeof value === 'string') {
      try { meta = JSON.parse(value); } catch (error) { return null; }
    }
    if (!meta || meta.protocol !== STATE_PROTOCOL || meta.version !== STATE_VERSION ||
        (roomId && meta.roomId !== roomId) || typeof meta.user !== 'string' ||
        (user && meta.user !== user) || typeof meta.ts !== 'number') return null;
    if (!Array.isArray(meta.requests)) meta.requests = [];
    return meta;
  }

  function ownerMatches(actual, expected) {
    return typeof actual === 'string' && typeof expected === 'string' &&
      actual.toLowerCase() === expected.toLowerCase();
  }

  function serializeState(state) {
    var copy = JSON.parse(JSON.stringify(state));
    var encoded = JSON.stringify(copy);
    function byteLength(value) {
      try { return unescape(encodeURIComponent(value)).length; }
      catch (error) { return value.length * 2; }
    }
    while (byteLength(encoded) > STATE_LIMIT &&
        (copy.queue.length || copy.playQueue.length)) {
      if (copy.queue.length) copy.queue.shift();
      else copy.playQueue.pop();
      encoded = JSON.stringify(copy);
    }
    if (byteLength(encoded) > STATE_LIMIT) {
      throw new Error('El estado de Ritmo supera el límite de Navidrome.');
    }
    return encoded;
  }

  function suggestionKey(item) {
    if (item.requestId) return item.addedBy + '\u0000' + item.requestId;
    return item.addedBy + '\u0000' + item.trackId;
  }

  function estimatePosition(state, now) {
    return state.isPlaying ? state.positionMs + Math.max(0, now - state.positionAt) : state.positionMs;
  }

  function normalizeServerUrl(value) {
    return String(value || '').trim().replace(/\/+$/, '').toLowerCase();
  }

  function encodeInvite(serverUrl, roomId) {
    var payload = JSON.stringify({
      app: 'sonaris-kv',
      protocol: STATE_PROTOCOL,
      version: STATE_VERSION,
      serverUrl: String(serverUrl || '').replace(/\/+$/, ''),
      roomId: roomId
    });
    try {
      var encoded = root.btoa(unescape(encodeURIComponent(payload)))
        .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
      return 'sonaris-ritmo1-' + encoded;
    } catch (error) {
      return '';
    }
  }

  function decodeInvite(value, serverUrl) {
    var text = String(value || '').trim();
    var roomId = text.match(/^[a-f0-9]{8}$/i);
    if (roomId) return { roomId: roomId[0].toLowerCase() };
    var match = text.match(/sonaris-ritmo1-([A-Za-z0-9_-]+)/);
    if (!match) throw new Error('Escribe el código de Ritmo o pega una invitación de Sonaris.');
    var payload;
    try {
      var base64 = match[1].replace(/-/g, '+').replace(/_/g, '/');
      while (base64.length % 4) base64 += '=';
      payload = JSON.parse(decodeURIComponent(escape(root.atob(base64))));
    } catch (error) {
      throw new Error('La invitación de Ritmo no es válida.');
    }
    if (!payload || payload.app !== 'sonaris-kv' || payload.protocol !== STATE_PROTOCOL ||
        payload.version !== STATE_VERSION ||
        !/^[a-f0-9]{8}$/i.test(payload.roomId || '') ||
        !/^https?:\/\//i.test(payload.serverUrl || '')) {
      throw new Error('La invitación de Ritmo no es válida.');
    }
    if (normalizeServerUrl(payload.serverUrl) !== normalizeServerUrl(serverUrl)) {
      throw new Error('La invitación pertenece a otra dirección de Navidrome.');
    }
    return { roomId: payload.roomId.toLowerCase() };
  }

  function create(options) {
    options = options || {};
    var api = options.api;
    var player = options.player;
    var username = options.username || (api && api.username) || '';
    var canDeleteOtherPlaylists = options.canDeleteOtherPlaylists || function () { return false; };
    var onChange = options.onChange || function () {};
    var setTimer = options.setInterval || function (callback, delay) {
      return root.setInterval(callback, delay);
    };
    var setDelay = options.setTimeout || function (callback, delay) {
      return root.setTimeout(callback, delay);
    };
    var clearTimer = options.clearInterval || function (id) {
      root.clearInterval(id);
    };
    var session = null;
    var state = null;
    var timer = null;
    var heartbeatTimer = null;
    var inviteTimer = null;
    var pendingInvites = [];
    var invitesBusy = false;
    var invitesPromise = Promise.resolve();
    var rejectedInvites = Object.create(null);
    var cleanupAttempts = Object.create(null);
    var busy = false;
    var tickPromise = Promise.resolve();
    var disposed = false;
    var lastError = '';
    var accepted = Object.create(null);
    var pending = Object.create(null);
    var submitting = Object.create(null);
    var outboxWritePromise = Promise.resolve();
    var requestSequence = 0;
    var lastSignature = '';

    function sessionSnapshot() {
      if (!session || !state) {
        return {
          active: false,
          role: 'none',
          invites: pendingInvites.slice(),
          error: lastError
        };
      }
      var suggestions = state.queue.filter(function (item) {
        var key = suggestionKey(item);
        return item.addedBy !== username && !item.accepted && !item.rejected &&
          !accepted[key];
      });
      return {
        active: true,
        role: session.role,
        sessionId: session.roomId,
        name: state.name,
        host: state.host,
        participants: state.participants.slice(),
        currentTrack: state.currentTrack,
        isPlaying: state.isPlaying,
        queueMode: state.queueMode || 'requests',
        invited: (state.invited || []).slice(),
        rejected: (state.rejected || []).slice(),
        playQueue: (state.playQueue || []).slice(),
        suggestions: suggestions,
        pending: Object.keys(pending).map(function (key) { return pending[key]; }),
        invite: encodeInvite(api.serverUrl, session.roomId),
        error: lastError
      };
    }

    function signature(snapshot) {
      if (!snapshot.active) return 'none:' + snapshot.error;
      return [
        snapshot.role, snapshot.sessionId, snapshot.name,
        snapshot.participants.map(function (item) { return item.user; }).join(','),
        snapshot.currentTrack ? snapshot.currentTrack.trackId : '',
        snapshot.isPlaying,
        snapshot.queueMode,
        (snapshot.invited || []).join(','),
        (snapshot.rejected || []).join(','),
        (snapshot.invites || []).map(function (item) { return item.sessionId; }).join(','),
        snapshot.playQueue.map(function (item) { return item.trackId; }).join(','),
        snapshot.suggestions.map(suggestionKey).join(','),
        snapshot.pending.map(function (item) { return item.id; }).join(','),
        snapshot.error
      ].join('|');
    }

    function notify(force) {
      var snapshot = sessionSnapshot();
      var nextSignature = signature(snapshot);
      if (!force && nextSignature === lastSignature) return;
      lastSignature = nextSignature;
      onChange(snapshot);
    }

    function fail(error) {
      lastError = error && error.message ? error.message : String(error || 'Error desconocido');
      notify(true);
    }

    function clearTimers() {
      if (timer !== null) clearTimer(timer);
      if (heartbeatTimer !== null) clearTimer(heartbeatTimer);
      timer = null;
      heartbeatTimer = null;
    }

    function getPlaylistId(name) {
      return api.getPlaylists().then(function (playlists) {
        var matches = (playlists || []).filter(function (playlist) {
          return playlist && playlist.name === name && ownerMatches(playlist.owner, username) &&
            typeof playlist.id === 'string' && playlist.id.trim();
        });
        if (matches.length !== 1) {
          throw new Error('Navidrome no devolvió un identificador único para la playlist "' + name + '".');
        }
        var match = matches[0];
        return match.id;
      });
    }

    function createPlaylist(name) {
      return api.createPlaylist(name).then(function (result) {
        var playlist = result && (result.playlist || result);
        if (playlist && playlist.id !== undefined && playlist.id !== null) {
          if (typeof playlist.id !== 'string' || !playlist.id.trim()) {
            throw new Error('Navidrome devolvió un identificador no válido para la playlist "' + name + '".');
          }
          return playlist.id;
        }
        return getPlaylistId(name);
      });
    }

    function setPlaylistMeta(id, name, comment) {
      return api.updatePlaylist(id, { name: name, comment: comment, isPublic: true });
    }

    function enqueueOutboxWrite(operation) {
      var write = outboxWritePromise.then(operation);
      outboxWritePromise = write.then(function () {}, function () {});
      return write;
    }

    function retryDelay(milliseconds) {
      return new Promise(function (resolve) {
        setDelay(resolve, milliseconds);
      });
    }

    function retryableCleanupError(error) {
      if (error && error.subsonicCode !== undefined) return false;
      if (error && typeof error.status === 'number') {
        return error.status === 408 || error.status === 429 || error.status >= 500;
      }
      return true;
    }

    function retryCleanupRead(operation, attempt) {
      var delays = [250, 750, 1500, 3000];
      return operation().catch(function (error) {
        if (attempt >= delays.length || !retryableCleanupError(error)) throw error;
        return retryDelay(delays[attempt]).then(function () {
          return retryCleanupRead(operation, attempt + 1);
        });
      });
    }

    function deletePlaylistAttempt(playlist, attempt) {
      return api.deletePlaylist(playlist.id).then(function () {
        return api.getPlaylists().then(function (playlists) {
          var stillExists = (playlists || []).some(function (candidate) {
            return candidate && String(candidate.id) === playlist.id;
          });
          if (stillExists) {
            throw new Error('Navidrome confirmó la petición, pero la playlist sigue existiendo.');
          }
        });
      }).catch(function (error) {
        var delays = [250, 750, 1500, 3000];
        return api.getPlaylists().then(function (playlists) {
          var stillExists = (playlists || []).some(function (candidate) {
            return candidate && String(candidate.id) === playlist.id;
          });
          if (!stillExists) return;
          if (attempt >= delays.length || !retryableCleanupError(error)) throw error;
          return retryDelay(delays[attempt]).then(function () {
            return deletePlaylistAttempt(playlist, attempt + 1);
          });
        }, function (verificationError) {
          if (attempt >= delays.length || !retryableCleanupError(error) ||
              !retryableCleanupError(verificationError)) {
            throw new Error((error && error.message ? error.message : String(error)) +
              '; no se pudo verificar la playlist: ' +
              (verificationError && verificationError.message ?
                verificationError.message : String(verificationError)));
          }
          return retryDelay(delays[attempt]).then(function () {
            return deletePlaylistAttempt(playlist, attempt + 1);
          });
        });
      });
    }

    function deletePlaylistVerified(playlist) {
      if (!playlist || typeof playlist.id !== 'string' || !playlist.id.trim()) {
        var invalidName = playlist && playlist.name ? '"' + playlist.name + '" ' : '';
        return Promise.reject(new Error('Playlist ' + invalidName +
          'no tiene un identificador válido para eliminarla'));
      }
      return deletePlaylistAttempt(playlist, 0).catch(function (error) {
        var name = playlist.name ? '"' + playlist.name + '" ' : '';
        throw new Error('Playlist ' + name + '(id ' + playlist.id + '): ' +
          (error && error.message ? error.message : String(error)));
      });
    }

    function deletePlaylists(playlists) {
      return playlists.filter(function (playlist) {
        return playlist !== null && playlist !== undefined;
      }).reduce(function (pendingDeletes, playlist) {
        if (typeof playlist === 'string') playlist = { id: playlist };
        return pendingDeletes.then(function (errors) {
          return deletePlaylistVerified(playlist).then(function () {
            return errors;
          }, function (error) {
            errors.push(error);
            return errors;
          });
        });
      }, Promise.resolve([]));
    }

    function cleanupFailure(ids, originalError) {
      return deletePlaylists(ids).then(function (errors) {
        if (!errors.length) throw originalError;
        var cleanupMessage = errors.map(function (error) {
          return error && error.message ? error.message : String(error);
        }).join('; ');
        var message = originalError && originalError.message ?
          originalError.message : String(originalError);
        throw new Error(message + ' No se pudieron limpiar las playlists temporales: ' +
          cleanupMessage);
      });
    }

    function cleanupSessionPlaylists(roomId, expectedHost, registeredIds) {
      return retryCleanupRead(function () {
        return api.getPlaylists();
      }, 0).then(function (playlists) {
        var knownIds = (registeredIds || []).filter(function (id) {
          return typeof id === 'string' && id.trim();
        });
        var candidates = (playlists || []).filter(function (playlist) {
          if (!playlist || isSocialProfilePlaylist(playlist)) return false;
          var stateMeta = parseState(playlist && playlist.comment);
          var outboxMeta = parseOutboxMeta(playlist && playlist.comment, roomId);
          return knownIds.indexOf(String(playlist.id)) !== -1 ||
            playlist.name === sessionPlaylistName(roomId) ||
            parseOutboxName(playlist.name || '', roomId) !== null ||
            (stateMeta && stateMeta.roomId === roomId) ||
            Boolean(outboxMeta);
        });
        return Promise.all(candidates.map(function (candidate) {
          if (typeof candidate.id !== 'string' || !candidate.id.trim()) {
            return { error: new Error('Playlist "' + (candidate.name || 'sin nombre') +
              '": Navidrome no devolvió un identificador válido') };
          }
          return retryCleanupRead(function () {
            return api.getPlaylist(candidate.id);
          }, 0).then(function (playlist) {
            var isRegistered = knownIds.indexOf(candidate.id) !== -1;
            var actualOwner = playlist.owner || candidate.owner;
            var sessionState = parseState(playlist.comment);
            if (sessionState && sessionState.roomId === roomId &&
                sessionState.host === expectedHost &&
                ownerMatches(actualOwner, sessionState.host)) {
              if (!ownerMatches(actualOwner, username) && !canDeleteOtherPlaylists()) return null;
              return { playlist: { id: candidate.id, name: candidate.name } };
            }
            if (isRegistered && candidate.name === sessionPlaylistName(roomId) &&
                ownerMatches(actualOwner, expectedHost)) {
              if (!ownerMatches(actualOwner, username) && !canDeleteOtherPlaylists()) return null;
              return { playlist: { id: candidate.id, name: candidate.name } };
            }
            var outboxMeta = parseOutboxMeta(playlist.comment, roomId);
            if (outboxMeta && ownerMatches(actualOwner, outboxMeta.user)) {
              if (!ownerMatches(actualOwner, username) && !canDeleteOtherPlaylists()) return null;
              return { playlist: { id: candidate.id, name: candidate.name } };
            }
            var namedUser = parseOutboxName(candidate.name || '', roomId);
            if (isRegistered && namedUser && ownerMatches(actualOwner, namedUser)) {
              if (!ownerMatches(actualOwner, username) && !canDeleteOtherPlaylists()) return null;
              return { playlist: { id: candidate.id, name: candidate.name } };
            }
            if (isRegistered) {
              return { error: new Error('Playlist "' + (candidate.name || 'sin nombre') +
                '" (id ' + candidate.id + '): el registro no coincide con los metadatos de Ritmo') };
            }
            return null;
          }, function (error) {
            return { error: new Error('Playlist "' + (candidate.name || 'sin nombre') +
              '" (id ' + candidate.id + '): no se pudo leer antes de eliminarla: ' +
              (error && error.message ? error.message : String(error))) };
          });
        })).then(function (results) {
          var failures = results.filter(function (result) {
            return result && result.error;
          }).map(function (result) { return result.error; });
          var verified = results.filter(function (result) {
            return result && result.playlist;
          }).map(function (result) { return result.playlist; });
          return deletePlaylists(verified).then(function (deleteErrors) {
            failures = failures.concat(deleteErrors);
            if (!failures.length) return;
            throw new Error('No se pudieron eliminar todas las playlists temporales de Ritmo: ' +
              failures.map(function (error) {
                return error && error.message ? error.message : String(error);
              }).join('; '));
          });
        });
      });
    }

    function cleanupOwnedOutbox(playlistId, roomId, user) {
      return retryCleanupRead(function () {
        return api.getPlaylists();
      }, 0).then(function (playlists) {
        var candidates = (playlists || []).filter(function (playlist) {
          return playlist && ownerMatches(playlist.owner, user) &&
            (playlist.id === playlistId ||
              playlist.name === outboxPlaylistName(roomId, user) ||
              Boolean(parseOutboxMeta(playlist.comment, roomId, user)));
        });
        return Promise.all(candidates.map(function (candidate) {
          if (typeof candidate.id !== 'string' || !candidate.id.trim()) {
            return { error: new Error('Playlist "' + (candidate.name || 'sin nombre') +
              '": Navidrome no devolvió un identificador válido') };
          }
          return retryCleanupRead(function () {
            return api.getPlaylist(candidate.id);
          }, 0).then(function (playlist) {
            var actualOwner = playlist.owner || candidate.owner;
            var registered = candidate.id === playlistId;
            var meta = parseOutboxMeta(playlist.comment, roomId, user);
            if (!ownerMatches(actualOwner, user) ||
                (!meta && !(registered &&
                  candidate.name === outboxPlaylistName(roomId, user)))) return null;
            return { playlist: { id: candidate.id, name: candidate.name } };
          }, function (error) {
            return { error: new Error('Playlist "' + (candidate.name || 'sin nombre') +
              '" (id ' + candidate.id + '): no se pudo leer antes de eliminarla: ' +
              (error && error.message ? error.message : String(error))) };
          });
        })).then(function (results) {
          var failures = results.filter(function (result) {
            return result && result.error;
          }).map(function (result) { return result.error; });
          var owned = results.filter(function (result) {
            return result && result.playlist;
          }).map(function (result) { return result.playlist; });
          return deletePlaylists(owned).then(function (errors) {
            failures = failures.concat(errors);
            if (failures.length) {
              throw new Error(failures.map(function (error) {
                return error && error.message ? error.message : String(error);
              }).join('; '));
            }
          });
        });
      });
    }

    function cleanupExpiredPlaylists(playlists) {
      var sessionCandidates = (playlists || []).filter(function (playlist) {
        return playlist && (isSessionPlaylistName(playlist.name) ||
          Boolean(parseState(playlist.comment)));
      });
      return Promise.all(sessionCandidates.map(function (candidate) {
        return retryCleanupRead(function () {
          return api.getPlaylist(candidate.id);
        }, 0).then(function (playlist) {
          var roomState = parseState(playlist.comment);
          var namedRoomId = isSessionPlaylistName(candidate.name) ?
            candidate.name.slice(SESSION_PREFIX.length, -2) : null;
          if (!roomState || (namedRoomId && roomState.roomId !== namedRoomId) ||
              !ownerMatches(candidate.owner, roomState.host)) {
            return null;
          }
          return {
            roomId: roomState.roomId,
            host: roomState.host,
            rejected: roomState.rejected,
            playlistIds: roomState.playlistIds,
            expired: Boolean(Date.now() - roomState.positionAt > HOST_TTL_MS ||
              (roomState.ended && Date.now() - roomState.positionAt > PARTICIPANT_TTL_MS))
          };
        });
      })).then(function (roomStates) {
        var expiredRooms = Object.create(null);
        var knownRooms = Object.create(null);
        roomStates.filter(Boolean).forEach(function (room) {
          knownRooms[room.roomId] = room;
          if (room.expired) {
            expiredRooms[room.roomId] = { host: room.host, playlistIds: room.playlistIds };
          }
        });
        var cleanup = Object.keys(expiredRooms).map(function (roomId) {
          if (cleanupAttempts[roomId] &&
              Date.now() - cleanupAttempts[roomId] < HEARTBEAT_MS) {
            return Promise.resolve();
          }
          return cleanupSessionPlaylists(
            roomId,
            expiredRooms[roomId].host,
            expiredRooms[roomId].playlistIds
          ).then(function () {
            delete cleanupAttempts[roomId];
          }, function (error) {
            cleanupAttempts[roomId] = Date.now();
            throw error;
          });
        });
        (playlists || []).forEach(function (candidate) {
          if (!candidate || !ownerMatches(candidate.owner, username) ||
              isSessionPlaylistName(candidate.name)) return;
          var outboxRoom = String(candidate.name || '').match(
            /^__sonaris_ritmo_v1_([a-f0-9]{8})_from_(.+)__$/);
          var listedMeta = parseOutboxMeta(candidate.comment);
          var roomId = outboxRoom ? outboxRoom[1] :
            (listedMeta && listedMeta.user === username ? listedMeta.roomId : null);
          if (!roomId) return;
          cleanup.push(retryCleanupRead(function () {
            return api.getPlaylist(candidate.id);
          }, 0).then(function (playlist) {
            var meta = parseOutboxMeta(playlist.comment, roomId, username);
            if (!meta) return;
            var room = knownRooms[roomId];
            var roomExpired = Boolean(expiredRooms[roomId]);
            if (roomExpired && room && ownerMatches(room.host, username)) return;
            var roomMissing = !room;
            var rejected = room && room.rejected.indexOf(username) !== -1;
            var stale = meta.ts <= Date.now() && Date.now() - meta.ts > HOST_TTL_MS;
            if (!roomExpired && !roomMissing && !rejected && !stale) return;
            return cleanupOwnedOutbox(candidate.id, roomId, username);
          }));
        });
        return Promise.all(cleanup);
      });
    }

    function writeHeartbeat(targetSession) {
      targetSession = targetSession || session;
      if (!targetSession || !targetSession.outboxId) return Promise.resolve();
      return enqueueOutboxWrite(function () {
        return setPlaylistMeta(
          targetSession.outboxId,
          targetSession.outboxName,
          serializeOutboxMeta(targetSession.roomId, username, Date.now(), false,
            targetSession.requests || [])
        );
      });
    }

    function writeState(nextState, targetSession) {
      targetSession = targetSession || session;
      if (!targetSession) return Promise.reject(new Error('La sala de Ritmo ya no está activa.'));
      return setPlaylistMeta(
        targetSession.sessionPlaylistId,
        sessionPlaylistName(targetSession.roomId),
        serializeState(nextState)
      );
    }

    function bindSession(role, roomId, playlistId, outboxId, nextState) {
      if (disposed) throw new Error('La conexión de Ritmo se ha cerrado.');
      session = {
        role: role,
        roomId: roomId,
        sessionPlaylistId: playlistId,
        outboxId: outboxId,
        outboxName: outboxPlaylistName(roomId, username),
        requests: []
      };
      state = nextState;
      lastError = '';
      accepted = Object.create(null);
      pending = Object.create(null);
      if (role === 'guest') {
        player.setPlaybackLocked(true);
        player.stop();
      }
      startTimers();
      notify(true);
    }

    function refreshInvites() {
      if (disposed || session) return Promise.resolve(sessionSnapshot());
      if (invitesBusy) return invitesPromise;
      invitesBusy = true;
      invitesPromise = api.getPlaylists().then(function (playlists) {
        return cleanupExpiredPlaylists(playlists).then(function () {
          return api.getPlaylists();
        });
      }).then(function (playlists) {
        var candidates = (playlists || []).filter(function (playlist) {
          return playlist && isSessionPlaylistName(playlist.name);
        });
        return Promise.all(candidates.map(function (candidate) {
          return api.getPlaylist(candidate.id).then(function (playlist) {
            var inviteState = parseState(playlist.comment);
            if (!inviteState || inviteState.ended || inviteState.host === username ||
                inviteState.invited.indexOf(username) === -1 ||
                inviteState.rejected.indexOf(username) !== -1 ||
                Date.now() - inviteState.positionAt > HOST_TTL_MS) return null;
            if (rejectedInvites[inviteState.roomId]) {
              if ((Number(inviteState.invitedAt[username]) || 0) !== rejectedInvites[inviteState.roomId]) {
                delete rejectedInvites[inviteState.roomId];
              } else {
                return null;
              }
            }
            return {
              sessionId: inviteState.roomId,
              name: inviteState.name,
              host: inviteState.host
            };
          });
        }));
      }).then(function (invites) {
        if (disposed || session) {
          invitesBusy = false;
          return sessionSnapshot();
        }
        pendingInvites = invites.filter(Boolean);
        pendingInvites.sort(function (left, right) {
          return left.name.toLowerCase().localeCompare(right.name.toLowerCase());
        });
        invitesBusy = false;
        lastError = '';
        notify(false);
        return sessionSnapshot();
      }, function (error) {
        invitesBusy = false;
        throw error;
      });
      return invitesPromise;
    }

    function inviteUser(targetUsername) {
      if (!session || session.role !== 'host') {
        return Promise.reject(new Error('Solo el anfitrión puede invitar amigos a Ritmo.'));
      }
      targetUsername = String(targetUsername || '');
      if (!targetUsername || targetUsername === username) {
        return Promise.reject(new Error('El perfil seleccionado no es válido.'));
      }
      if (state.invited.indexOf(targetUsername) !== -1 &&
          state.rejected.indexOf(targetUsername) === -1) {
        return Promise.reject(new Error('Ese amigo ya tiene una invitación pendiente.'));
      }
      if (state.invited.length >= INVITE_LIMIT) {
        return Promise.reject(new Error('La sala alcanzó el límite de invitaciones.'));
      }
      if (busy) {
        return tickPromise.then(function () { return inviteUser(targetUsername); });
      }
      busy = true;
      var activeSession = session;
      var nextState = JSON.parse(JSON.stringify(state));
      nextState.invited = nextState.invited || [];
      nextState.rejected = nextState.rejected || [];
      nextState.invitedAt = nextState.invitedAt || {};
      if (nextState.invited.indexOf(targetUsername) === -1) nextState.invited.push(targetUsername);
      nextState.rejected = nextState.rejected.filter(function (user) {
        return user !== targetUsername;
      });
      nextState.invitedAt[targetUsername] =
        Math.max(Date.now(), Number(nextState.invitedAt[targetUsername]) || 0) + 1;
      var operation = writeState(nextState, activeSession).then(function () {
        if (session !== activeSession) return sessionSnapshot();
        state = nextState;
        lastError = '';
        notify(true);
        return sessionSnapshot();
      });
      tickPromise = operation.then(function (result) {
        busy = false;
        return result;
      }, function (error) {
        busy = false;
        throw error;
      });
      return tickPromise;
    }

    function rejectInvite(roomId) {
      if (disposed || session) {
        return Promise.reject(new Error('No puedes rechazar una invitación mientras estás en una sala.'));
      }
      var invitation;
      try { invitation = decodeInvite(roomId, api.serverUrl); }
      catch (error) { return Promise.reject(error); }
      var playlistName = sessionPlaylistName(invitation.roomId);
      var inviteTimestamp = 0;
      return api.getPlaylists().then(function (playlists) {
        var candidate = (playlists || []).filter(function (playlist) {
          return playlist && playlist.name === playlistName;
        })[0];
        if (!candidate) throw new Error('No se encontró esa invitación en Navidrome.');
        return api.getPlaylist(candidate.id).then(function (playlist) {
          var inviteState = parseState(playlist.comment);
          if (!inviteState || inviteState.roomId !== invitation.roomId ||
              !ownerMatches(candidate.owner, inviteState.host) ||
              inviteState.invited.indexOf(username) === -1 ||
              inviteState.rejected.indexOf(username) !== -1) {
            throw new Error('Esta invitación de Ritmo no está dirigida a tu perfil.');
          }
          if (inviteState.participants.some(function (participant) {
            return participant.user === username;
          })) {
            throw new Error('Ya aceptaste esta invitación.');
          }
          inviteTimestamp = Number(inviteState.invitedAt[username]) || 0;
          return api.getPlaylists().then(function (playlists) {
            var outboxName = outboxPlaylistName(invitation.roomId, username);
            var existing = (playlists || []).filter(function (item) {
              return item && item.name === outboxName;
            })[0];
            var createdId = null;
            var prepare = existing ? Promise.resolve(existing.id) :
              createPlaylist(outboxName).then(function (id) {
                createdId = id;
                return id;
              });
            return prepare.then(function (outboxId) {
              if (!existing) {
                return setPlaylistMeta(outboxId, outboxName,
                  serializeOutboxMeta(invitation.roomId, username,
                    Math.max(Date.now(), inviteTimestamp), true));
              }
              if (!ownerMatches(existing.owner, username)) {
                throw new Error('La playlist de respuesta no pertenece a esta cuenta.');
              }
              return api.getPlaylist(outboxId).then(function (outbox) {
                var meta = parseOutboxMeta(outbox.comment, invitation.roomId, username);
                if (!meta) {
                  throw new Error('La playlist de respuesta existente no es de Ritmo.');
                }
                if (meta.rejected !== true && Date.now() - meta.ts >= 0 &&
                    Date.now() - meta.ts < PARTICIPANT_TTL_MS) {
                  throw new Error('Esta cuenta ya está conectada a la sala desde otro dispositivo.');
                }
                var indices = (outbox.entry || []).map(function (_track, index) { return index; });
                var clear = indices.length ?
                  api.updatePlaylist(outboxId, { songIndexesToRemove: indices }) : Promise.resolve();
                return clear.then(function () {
                  return setPlaylistMeta(outboxId, outboxName,
                    serializeOutboxMeta(invitation.roomId, username,
                      Math.max(Date.now(), inviteTimestamp), true));
                });
              });
            }).catch(function (error) {
              if (!createdId) throw error;
              return cleanupFailure([{ id: createdId, name: outboxName }], error);
            });
          });
        });
      }).then(function () {
        rejectedInvites[invitation.roomId] = inviteTimestamp;
        pendingInvites = pendingInvites.filter(function (invite) {
          return invite.sessionId !== invitation.roomId;
        });
        lastError = '';
        notify(true);
        return sessionSnapshot();
      });
    }

    function startTimers() {
      clearTimers();
      timer = setTimer(runTick, session.role === 'host' ? HOST_TICK_MS : GUEST_TICK_MS);
      var activeSession = session;
      heartbeatTimer = setTimer(function () {
        writeHeartbeat(activeSession).catch(function (error) {
          if (session === activeSession) fail(error);
        });
      }, HEARTBEAT_MS);
      runTick();
    }

    function createSession(name) {
      if (disposed) return Promise.reject(new Error('La conexión de Ritmo se ha cerrado.'));
      if (session) return Promise.reject(new Error('Ya estás en una sala de Ritmo.'));
      name = String(name || '').trim().slice(0, 80) || 'Sala de escucha';
      var roomId;
      try {
        var bytes = new Uint8Array(4);
        root.crypto.getRandomValues(bytes);
        roomId = Array.prototype.map.call(bytes, function (byte) {
          return ('0' + byte.toString(16)).slice(-2);
        }).join('');
      } catch (error) {
        roomId = ('00000000' + Math.floor(Math.random() * 0x100000000).toString(16)).slice(-8);
      }
      var playlistId = null;
      var outboxId = null;
      var sessionName = sessionPlaylistName(roomId);
      var outboxName = outboxPlaylistName(roomId, username);
      var initialState = makeInitialState(roomId, username, name);
      return createPlaylist(sessionName).then(function (id) {
        playlistId = id;
        return createPlaylist(outboxName);
      }).then(function (id) {
        outboxId = id;
        initialState.playlistIds = [playlistId, outboxId];
        return setPlaylistMeta(playlistId, sessionName, serializeState(initialState));
      }).then(function () {
        return setPlaylistMeta(outboxId, outboxName,
          serializeOutboxMeta(roomId, username, Date.now()));
      }).then(function () {
        bindSession('host', roomId, playlistId, outboxId, initialState);
        return sessionSnapshot();
      }).catch(function (error) {
        return cleanupFailure([
          outboxId && { id: outboxId, name: outboxName },
          playlistId && { id: playlistId, name: sessionName }
        ], error);
      });
    }

    function joinSession(inviteOrSid, requireDirectInvite) {
      if (disposed) return Promise.reject(new Error('La conexión de Ritmo se ha cerrado.'));
      if (session) return Promise.reject(new Error('Ya estás en una sala de Ritmo.'));
      var invitation;
      try { invitation = decodeInvite(inviteOrSid, api.serverUrl); }
      catch (error) { return Promise.reject(error); }
      var roomId = invitation.roomId;
      var playlistName = sessionPlaylistName(roomId);
      var outboxName = outboxPlaylistName(roomId, username);
      var sessionPlaylistId = null;
      var outboxId = null;
      var cleanupOutbox = false;
      var nextState = null;
      var sessionPlaylistOwner = null;
      return api.getPlaylists().then(function (playlists) {
        var match = (playlists || []).filter(function (playlist) {
          return playlist.name === playlistName;
        })[0];
        if (!match) throw new Error('No se encontró esa sala en Navidrome.');
        sessionPlaylistOwner = match.owner;
        sessionPlaylistId = match.id;
        return api.getPlaylist(sessionPlaylistId);
      }).then(function (playlist) {
        nextState = parseState(playlist.comment);
        if (!nextState || nextState.roomId !== roomId) throw new Error('La sala no contiene un estado Ritmo válido.');
        if (!ownerMatches(sessionPlaylistOwner, nextState.host)) {
          throw new Error('El propietario de la playlist no coincide con el anfitrión de Ritmo.');
        }
        if (nextState.ended) throw new Error('El anfitrión ya ha cerrado esta sala.');
        if (requireDirectInvite && (nextState.invited.indexOf(username) === -1 ||
            nextState.rejected.indexOf(username) !== -1)) {
          throw new Error('Esta invitación de Ritmo no está dirigida a tu perfil.');
        }
        if (Date.now() - nextState.positionAt > HOST_TTL_MS) {
          throw new Error('El anfitrión lleva demasiado tiempo desconectado.');
        }
        if (nextState.host === username) throw new Error('Necesitas una cuenta Navidrome distinta a la del anfitrión.');
        if (nextState.kicked.indexOf(username) !== -1) throw new Error('El anfitrión te ha bloqueado en esta sala.');
        var alreadyJoined = nextState.participants.some(function (participant) {
          return participant.user === username;
        });
        if (!alreadyJoined && nextState.participants.length >= nextState.maxUsers) {
          throw new Error('La sala ha alcanzado el límite de participantes.');
        }
        return api.getPlaylists();
      }).then(function (playlists) {
        var existing = (playlists || []).filter(function (playlist) {
          return playlist.name === outboxName;
        })[0];
        if (!existing) {
          cleanupOutbox = true;
          return createPlaylist(outboxName);
        }
        outboxId = existing.id;
        return api.getPlaylist(existing.id).then(function (playlist) {
          var meta = parseOutboxMeta(playlist.comment, roomId, username);
          if (!ownerMatches(existing.owner, username) || !meta) {
            throw new Error('La playlist temporal existente no pertenece a esta sesión de Ritmo.');
          }
          if (meta.rejected !== true && Date.now() - meta.ts >= 0 &&
              Date.now() - meta.ts < PARTICIPANT_TTL_MS) {
            throw new Error('Esta cuenta ya está conectada a la sala desde otro dispositivo.');
          }
          cleanupOutbox = true;
          var indices = (playlist.entry || []).map(function (_track, index) { return index; });
          return indices.length ?
            api.updatePlaylist(existing.id, { songIndexesToRemove: indices }).then(function () { return existing.id; }) :
            existing.id;
        });
      }).then(function (id) {
        outboxId = id;
        return setPlaylistMeta(outboxId, outboxName,
          serializeOutboxMeta(roomId, username, Date.now()));
      }).then(function () {
        bindSession('guest', roomId, sessionPlaylistId, outboxId, nextState);
        return sessionSnapshot();
      }).catch(function (error) {
        if (!outboxId || !cleanupOutbox) throw error;
        return cleanupFailure([{ id: outboxId, name: outboxName }], error);
      });
    }

    function joinInvitedSession(roomId) {
      return joinSession(String(roomId || ''), true);
    }

    function findAttribution(trackId, sourceState) {
      for (var index = sourceState.queue.length - 1; index >= 0; index -= 1) {
        if (sourceState.queue[index].trackId === trackId) return sourceState.queue[index];
      }
      return null;
    }

    function capturePlaybackState(targetState, now) {
      var track = player.getCurrentTrack();
      var playback = player.getPlaybackState();
      var queue = player.getQueue();
      var current = track && track.id ?
        { trackId: String(track.id), addedBy: username, addedAt: now } : null;
      if (current) {
        var attribution = findAttribution(current.trackId, targetState);
        if (attribution) current.addedBy = attribution.addedBy;
      }
      var upcoming = queue.tracks.slice(queue.index + 1);
      targetState.currentTrack = current;
      targetState.isPlaying = Boolean(playback.isPlaying);
      targetState.positionMs = Math.max(0, Number(playback.positionSeconds) || 0) * 1000;
      targetState.positionAt = now;
      targetState.playQueue = upcoming.slice(0, PLAY_QUEUE_LIMIT).map(function (item) {
        var attribution = item && item.id ? findAttribution(String(item.id), targetState) : null;
        return {
          trackId: String(item.id),
          addedBy: attribution ? attribution.addedBy : username
        };
      });
    }

    function insertNext(track) {
      if (typeof player.insertNext === 'function') player.insertNext(track);
      else player.addToQueue(track);
    }

    function hostTick(activeSession) {
      activeSession.closeWhenEmpty = false;
      return api.getPlaylists().then(function (playlists) {
        if (session !== activeSession) return [];
        var outboxes = (playlists || []).filter(function (playlist) {
          return parseOutboxName(playlist.name || '', activeSession.roomId) !== null;
        });
        outboxes.sort(function (left, right) {
          return String(left.name || '').localeCompare(String(right.name || ''));
        });
        return Promise.all(outboxes.map(function (outbox) {
          return api.getPlaylist(outbox.id).then(function (playlist) {
            var guest = parseOutboxName(outbox.name || '', activeSession.roomId);
            var meta = parseOutboxMeta(playlist.comment, activeSession.roomId, guest);
            if (!ownerMatches(outbox.owner, guest) || !meta) return null;
            return { list: outbox, playlist: playlist, meta: meta };
          });
        }));
      }).then(function (outboxes) {
        if (session !== activeSession) return;
        outboxes = outboxes.filter(Boolean);
        var now = Date.now();
        var nextState = JSON.parse(JSON.stringify(state));
        nextState.playlistIds = nextState.playlistIds || [];
        var participants = [];
        var newSuggestions = [];
        outboxes.forEach(function (entry) {
          var guest = parseOutboxName(entry.list.name || '', activeSession.roomId);
          if (typeof entry.list.id === 'string' &&
              nextState.playlistIds.indexOf(entry.list.id) === -1) {
            nextState.playlistIds.push(entry.list.id);
          }
          if (!guest || guest === username) return;
          var meta = parseOutboxMeta(entry.playlist.comment, activeSession.roomId, guest);
          if (!meta || nextState.kicked.indexOf(guest) !== -1) return;
          if (meta.rejected === true) {
            var invitationAt = Number(nextState.invitedAt[guest]) || nextState.started;
            if (nextState.invited.indexOf(guest) !== -1 && meta.ts >= invitationAt &&
                !nextState.participants.some(function (participant) {
                  return participant.user === guest;
                }) && nextState.rejected.indexOf(guest) === -1) {
              nextState.rejected.push(guest);
            }
            return;
          }
          var previous = nextState.participants.filter(function (item) { return item.user === guest; })[0];
          if (typeof meta.ts === 'number' && now - meta.ts < PARTICIPANT_TTL_MS) {
            participants.push({
              user: guest,
              joinedAt: previous ? previous.joinedAt : meta.ts,
              lastHeartbeat: meta.ts
            });
          }
          var requestEntries = entry.meta.requests || [];
          var matchedRequests = Object.create(null);
          (entry.playlist.entry || []).forEach(function (track) {
            if (!track.id) return;
            var trackId = String(track.id);
            var requestIndex = requestEntries.findIndex(function (candidate, index) {
              return String(candidate.trackId) === trackId && !matchedRequests[index];
            });
            var request = requestIndex >= 0 ? requestEntries[requestIndex] : null;
            if (requestIndex >= 0) matchedRequests[requestIndex] = true;
            var suggestion = {
              trackId: trackId,
              addedBy: guest,
              addedAt: request && Number(request.addedAt) || now,
              requestId: request && request.requestId ||
                'legacy-' + guest + '-' + entry.meta.ts + '-' + trackId
            };
            var key = suggestionKey(suggestion);
            if (!nextState.queue.some(function (item) { return suggestionKey(item) === key; })) {
              nextState.queue.push(suggestion);
              newSuggestions.push(suggestion);
            }
          });
        });
        participants.sort(function (a, b) { return a.joinedAt - b.joinedAt; });
        nextState.participants = participants.slice(0, nextState.maxUsers);
        nextState.hadParticipants = Boolean(nextState.hadParticipants || participants.length);
        var closeWhenEmpty = nextState.hadParticipants && !nextState.participants.length;
        nextState.queue = nextState.queue.slice(-SUGGESTION_LIMIT);
        newSuggestions.forEach(function (item) {
          var key = suggestionKey(item);
          if (!pending[key]) pending[key] = item;
        });
        var processOpenQueue = nextState.queueMode === 'open' ?
          newSuggestions.reduce(function (work, item) {
            return work.then(function () {
              if (session !== activeSession) return;
              return api.getSong(item.trackId).then(function (track) {
                if (!track) throw new Error('No se encontró una canción solicitada en Navidrome.');
                insertNext(track);
                item.accepted = true;
                accepted[suggestionKey(item)] = true;
                delete pending[suggestionKey(item)];
              });
            });
          }, Promise.resolve()) : Promise.resolve();
        return processOpenQueue.then(function () {
          if (session !== activeSession) return;
          // La hora se toma junto a la posición, no antes de las peticiones anteriores.
          capturePlaybackState(nextState, Date.now());
          return api.getPlaylist(activeSession.sessionPlaylistId).then(function (roomPlaylist) {
            if (session !== activeSession) return;
            var latestState = parseState(roomPlaylist.comment);
            if (latestState && latestState.roomId === activeSession.roomId) {
              latestState.invited.forEach(function (user) {
                if (nextState.invited.indexOf(user) === -1 &&
                    latestState.kicked.indexOf(user) === -1) nextState.invited.push(user);
              });
              latestState.rejected.forEach(function (user) {
                if (nextState.rejected.indexOf(user) === -1) nextState.rejected.push(user);
              });
              Object.keys(latestState.invitedAt).forEach(function (user) {
                nextState.invitedAt[user] = latestState.invitedAt[user];
              });
              latestState.playlistIds.forEach(function (id) {
                if (nextState.playlistIds.indexOf(id) === -1) nextState.playlistIds.push(id);
              });
              nextState.kicked = latestState.kicked;
            }
            state = nextState;
            return writeState(nextState, activeSession);
          }).then(function () {
            if (session !== activeSession) return;
            activeSession.closeWhenEmpty = closeWhenEmpty;
            lastError = '';
            notify(false);
          });
        });
      });
    }

    function clearPendingFromState(nextState, activeSession) {
      Object.keys(pending).forEach(function (key) {
        var status = nextState.queue.filter(function (entry) {
          return suggestionKey(entry) === key;
        })[0];
        if ((status && (status.accepted || status.rejected)) ||
            (!status && pending[key].submittedAt &&
              Date.now() - pending[key].submittedAt > 60000)) {
          delete pending[key];
        }
      });
      var completed = Object.create(null);
      nextState.queue.forEach(function (item) {
        if (item.addedBy === username && item.requestId && (item.accepted || item.rejected)) {
          completed[item.requestId] = true;
        }
      });
      if (!activeSession || activeSession.role !== 'guest' || !Object.keys(completed).length) {
        return Promise.resolve();
      }
      return enqueueOutboxWrite(function () {
        if (session !== activeSession) return;
        return api.getPlaylist(activeSession.outboxId).then(function (outbox) {
          var meta = parseOutboxMeta(outbox.comment, activeSession.roomId, username);
          if (!meta) throw new Error('No se pudo validar el buzón de solicitudes de Ritmo.');
          var requests = meta.requests || [];
          var remaining = requests.filter(function (request) {
            return !completed[request.requestId];
          });
          if (remaining.length === requests.length) return;
          var entries = outbox.entry || [];
          var matchedEntries = Object.create(null);
          var removeIndices = [];
          requests.forEach(function (request) {
            var entryIndex = entries.findIndex(function (entry, index) {
              return !matchedEntries[index] &&
                String(entry.id) === String(request.trackId);
            });
            if (entryIndex < 0) return;
            matchedEntries[entryIndex] = true;
            if (completed[request.requestId]) removeIndices.push(entryIndex);
          });
          return api.updatePlaylist(activeSession.outboxId, {
            name: activeSession.outboxName,
            isPublic: true,
            comment: serializeOutboxMeta(
              activeSession.roomId, username, Date.now(), false, remaining
            ),
            songIndexesToRemove: removeIndices
          }).then(function () {
            activeSession.requests = remaining;
          });
        });
      }).catch(function (error) {
        if (session === activeSession) fail(error);
        throw error;
      });
    }

    // Si el reloj de este equipo no coincide con el del anfitrión, la posición saldría
    // desplazada. El menor retraso visto entre estados nuevos aproxima la diferencia.
    function clockSkew(activeSession, nextState) {
      if (activeSession.seenAt !== undefined && activeSession.seenAt !== nextState.positionAt) {
        var delay = Date.now() - nextState.positionAt;
        activeSession.minDelay = activeSession.minDelay === undefined ?
          delay : Math.min(activeSession.minDelay, delay);
      }
      activeSession.seenAt = nextState.positionAt;
      return Math.abs(activeSession.minDelay || 0) > 4000 ? activeSession.minDelay : 0;
    }

    function guestTick(activeSession) {
      return api.getPlaylist(activeSession.sessionPlaylistId).then(null, function (error) {
        return api.getPlaylists().then(function (playlists) {
          if (session !== activeSession) return null;
          var roomExists = (playlists || []).some(function (playlist) {
            return playlist && playlist.id === activeSession.sessionPlaylistId &&
              playlist.name === sessionPlaylistName(activeSession.roomId);
          });
          if (!roomExists) return leave('El anfitrión ha cerrado la sala.');
          throw error;
        });
      }).then(function (playlist) {
        if (!playlist) return;
        if (session !== activeSession) return;
        var nextState = parseState(playlist.comment);
        if (!nextState || nextState.roomId !== activeSession.roomId) throw new Error('La sala dejó de estar disponible.');
        if (nextState.ended) return leave('El anfitrión ha cerrado la sala.');
        if (Date.now() - nextState.positionAt > HOST_TTL_MS) {
          return leave('El anfitrión lleva demasiado tiempo desconectado.');
        }
        if (nextState.kicked.indexOf(username) !== -1) return leave('El anfitrión te ha expulsado de la sala.');
        state = nextState;
        return clearPendingFromState(nextState, activeSession).then(function () {
          var hostTrackId = nextState.currentTrack && nextState.currentTrack.trackId;
          var local = player.getCurrentTrack();
          var target = estimatePosition(nextState, Date.now() - clockSkew(activeSession, nextState)) / 1000;
          var currentPlayback = player.getPlaybackState();
          var localQueue = player.getQueue();
          var localUpcoming = localQueue.tracks.slice(localQueue.index + 1);
          var queueIds = (nextState.playQueue || []).map(function (item) { return item.trackId; });
          var localQueueIds = localUpcoming.map(function (track) { return String(track.id); });
          var needsQueueChange = queueIds.length !== localQueueIds.length ||
            queueIds.some(function (id, index) { return id !== localQueueIds[index]; });
          function loadUpcoming() {
            return Promise.all((nextState.playQueue || []).map(function (item) {
              return api.getSong(item.trackId).then(function (track) {
                if (!track) throw new Error('No se encontró una canción de la cola compartida.');
                return track;
              });
            }));
          }
          if (!hostTrackId) {
            if (local) player.stop();
            if (!queueIds.length) {
              lastError = '';
              notify(false);
              return;
            }
            if (!needsQueueChange && !local) {
              lastError = '';
              notify(false);
              return;
            }
            return loadUpcoming().then(function (tracks) {
              if (session !== activeSession) return;
              player.setSynchronizedQueue(tracks);
              lastError = '';
              notify(false);
            });
          }
          var needsLoad = !local || String(local.id) !== String(hostTrackId);
          var needsSeek = Math.abs(currentPlayback.positionSeconds - target) > 2;
          var needsPlayChange = currentPlayback.isPlaying !== nextState.isPlaying;
          if (!needsLoad && !needsSeek && !needsPlayChange && !needsQueueChange) {
            lastError = '';
            notify(false);
            return;
          }
          if (needsLoad) {
            return Promise.all([
              api.getSong(hostTrackId),
              needsQueueChange ? loadUpcoming() : Promise.resolve(null)
            ]).then(function (results) {
              if (session !== activeSession) return;
              var track = results[0];
              if (!track) throw new Error('No se encontró la canción actual en Navidrome.');
              player.setSynchronizedPlayback(track, api, target, nextState.isPlaying, results[1]);
            }).then(function () {
              lastError = '';
              notify(false);
            });
          }
          if (needsQueueChange) {
            return loadUpcoming().then(function (tracks) {
              if (session !== activeSession) return;
              player.setSynchronizedPlayback(local, api, target, nextState.isPlaying, tracks);
              lastError = '';
              notify(false);
            });
          }
          player.setSynchronizedPlayback(local, api, target, nextState.isPlaying);
          lastError = '';
          notify(false);
        });
      });
    }

    function runTick(waitForNextTick) {
      if (!session) return Promise.resolve();
      if (busy) {
        return waitForNextTick ? tickPromise.then(function () {
          return session ? runTick() : undefined;
        }) : tickPromise;
      }
      busy = true;
      var activeSession = session;
      var task = activeSession.role === 'host' ? hostTick(activeSession) : guestTick(activeSession);
      tickPromise = task.catch(function (error) {
        if (session === activeSession) fail(error);
      }).then(function () {
        busy = false;
        if (session === activeSession && activeSession.role === 'host' &&
            activeSession.closeWhenEmpty) {
          activeSession.closeWhenEmpty = false;
          return leave('La sala se cerró automáticamente al quedar solo el anfitrión.')
            .catch(function (error) { fail(error); });
        }
      });
      return tickPromise;
    }

    function suggestTrack(trackId) {
      if (!session || session.role !== 'guest') {
        return Promise.reject(new Error('Solo los invitados pueden sugerir canciones.'));
      }
      trackId = String(trackId || '');
      if (!trackId) return Promise.reject(new Error('La canción no tiene un identificador de Navidrome.'));
      if (submitting[trackId]) {
        return Promise.reject(new Error('La solicitud de esta canción ya se está enviando.'));
      }
      var activeSession = session;
      var requestId = Date.now().toString(36) + '-' +
        (++requestSequence).toString(36) + '-' + Math.random().toString(36).slice(2, 8);
      var request = { requestId: requestId, trackId: trackId, addedAt: Date.now() };
      var key = username + '\u0000' + requestId;
      submitting[trackId] = true;
      var write = enqueueOutboxWrite(function () {
        if (session !== activeSession) throw new Error('La sala de Ritmo ya no está activa.');
        return api.getPlaylist(activeSession.outboxId).then(function () {
          var requests = (activeSession.requests || []).concat([request]);
          return api.updatePlaylist(activeSession.outboxId, {
            name: activeSession.outboxName,
            isPublic: true,
            comment: serializeOutboxMeta(
              activeSession.roomId, username, Date.now(), false, requests
            ),
            songIdsToAdd: [trackId]
          }).then(function () {
            activeSession.requests = requests;
          });
        });
      });
      return write.then(function () {
        if (session !== activeSession) throw new Error('La sala de Ritmo ya no está activa.');
        pending[key] = Object.assign({}, request, {
          id: trackId,
          title: 'Canción solicitada',
          artist: '',
          addedBy: username
        });
        lastError = '';
        notify(true);
      }).then(function (result) {
        delete submitting[trackId];
        return result;
      }, function (error) {
        delete submitting[trackId];
        throw error;
      });
    }

    function acceptSuggestion(item) {
      if (!session || session.role !== 'host' || !item) {
        return Promise.reject(new Error('Solo el anfitrión puede aceptar sugerencias.'));
      }
      var key = suggestionKey(item);
      if (busy) return tickPromise.then(function () { return acceptSuggestion(item); });
      var activeSession = session;
      busy = true;
      var operation = Promise.resolve().then(function () {
        var current = state.queue.filter(function (entry) {
          return suggestionKey(entry) === key;
        })[0];
        if (!current || current.accepted || current.rejected) {
          throw new Error('La solicitud ya no está pendiente.');
        }
        var nextState = JSON.parse(JSON.stringify(state));
        var nextItem = nextState.queue.filter(function (entry) {
          return suggestionKey(entry) === key;
        })[0];
        return api.getSong(item.trackId).then(function (track) {
          if (!track) throw new Error('No se encontró la canción en Navidrome.');
          insertNext(track);
          nextItem.accepted = true;
          capturePlaybackState(nextState, Date.now());
          return writeState(nextState, activeSession).then(function () {
            if (session !== activeSession) return;
            state = nextState;
            accepted[key] = true;
            delete pending[key];
            lastError = '';
            notify(true);
          });
        });
      });
      tickPromise = operation.then(function (result) {
        busy = false;
        return result;
      }, function (error) {
        busy = false;
        throw error;
      });
      return tickPromise;
    }

    function rejectSuggestion(item) {
      if (!session || session.role !== 'host' || !item) {
        return Promise.reject(new Error('Solo el anfitrión puede rechazar sugerencias.'));
      }
      if (busy) return tickPromise.then(function () { return rejectSuggestion(item); });
      var key = suggestionKey(item);
      var activeSession = session;
      busy = true;
      var nextState = JSON.parse(JSON.stringify(state));
      var current = nextState.queue.filter(function (entry) {
        return suggestionKey(entry) === key;
      })[0];
      if (!current || current.accepted || current.rejected) {
        busy = false;
        return Promise.reject(new Error('La solicitud ya no está pendiente.'));
      }
      current.rejected = true;
      var operation = writeState(nextState, activeSession).then(function () {
        if (session !== activeSession) return;
        state = nextState;
        delete pending[key];
        lastError = '';
        notify(true);
      });
      tickPromise = operation.then(function (result) {
        busy = false;
        return result;
      }, function (error) {
        busy = false;
        throw error;
      });
      return tickPromise;
    }

    function kickUser(targetUsername) {
      if (!session || session.role !== 'host') {
        return Promise.reject(new Error('Solo el anfitrión puede expulsar de la sala.'));
      }
      if (!targetUsername || targetUsername === username) {
        return Promise.reject(new Error('El perfil seleccionado no es válido.'));
      }
      if (busy) return tickPromise.then(function () { return kickUser(targetUsername); });
      var activeSession = session;
      var nextState = JSON.parse(JSON.stringify(state));
      if (nextState.kicked.indexOf(targetUsername) === -1) nextState.kicked.push(targetUsername);
      nextState.participants = nextState.participants.filter(function (item) {
        return item.user !== targetUsername;
      });
      nextState.invited = nextState.invited.filter(function (user) { return user !== targetUsername; });
      // Expulsar al último invitado no debe cerrar la sala.
      if (!nextState.participants.length) nextState.hadParticipants = false;
      busy = true;
      var operation = writeState(nextState, activeSession).then(function () {
        if (session !== activeSession) return sessionSnapshot();
        state = nextState;
        lastError = '';
        notify(true);
        return sessionSnapshot();
      });
      tickPromise = operation.then(function (result) {
        busy = false;
        return result;
      }, function (error) {
        busy = false;
        throw error;
      });
      return tickPromise;
    }

    function setQueueMode(mode) {
      if (!session || session.role !== 'host') {
        return Promise.reject(new Error('Solo el anfitrión puede cambiar el modo de la cola.'));
      }
      if (mode !== 'open' && mode !== 'requests') {
        return Promise.reject(new Error('El modo de cola seleccionado no es válido.'));
      }
      if (state.queueMode === mode) return Promise.resolve(sessionSnapshot());
      if (busy) return tickPromise.then(function () { return setQueueMode(mode); });
      var activeSession = session;
      var nextState = JSON.parse(JSON.stringify(state));
      nextState.queueMode = mode;
      busy = true;
      var operation = writeState(nextState, activeSession).then(function () {
        if (session !== activeSession) return sessionSnapshot();
        state = nextState;
        lastError = '';
        notify(true);
        return sessionSnapshot();
      });
      tickPromise = operation.then(function (result) {
        busy = false;
        return result;
      }, function (error) {
        busy = false;
        throw error;
      });
      return tickPromise;
    }

    function leave(reason) {
      if (!session) return Promise.resolve();
      var oldSession = session;
      var oldState = state;
      var pendingTick = busy ? tickPromise : Promise.resolve();
      clearTimers();
      session = null;
      state = null;
      if (oldSession.role === 'guest') player.setPlaybackLocked(false);
      var cleanupErrors = [];
      var work = Promise.resolve();
      if (oldSession.role === 'guest') {
        work = outboxWritePromise.then(null, function (error) {
          cleanupErrors.push(error);
        });
      }
      if (oldSession.role === 'host' && oldState) {
        oldState = JSON.parse(JSON.stringify(oldState));
        oldState.ended = true;
        work = pendingTick.then(function () {
          return writeState(oldState, oldSession);
        }).then(null, function (error) {
          cleanupErrors.push(error);
        });
      }
      return work.then(function () {
        var hostUnavailable = oldSession.role === 'guest' &&
          (reason === 'El anfitrión ha cerrado la sala.' ||
            reason === 'El anfitrión lleva demasiado tiempo desconectado.');
        var cleanup = oldSession.role === 'host' || hostUnavailable ?
          cleanupSessionPlaylists(oldSession.roomId, username, oldState.playlistIds) :
          cleanupOwnedOutbox(oldSession.outboxId, oldSession.roomId, username);
        return cleanup.then(null, function (error) {
          cleanupErrors.push(error);
        });
      }).then(function () {
        var cleanupMessage = cleanupErrors.map(function (error) {
          return error && error.message ? error.message : String(error);
        }).join('; ');
        lastError = reason || '';
        if (cleanupMessage) {
          lastError = (lastError ? lastError + ' ' : '') +
            'No se pudo completar la limpieza de Ritmo: ' + cleanupMessage;
        }
        pending = Object.create(null);
        accepted = Object.create(null);
        notify(true);
        if (cleanupErrors.length) throw new Error(lastError);
      });
    }

    function close() {
      disposed = true;
      if (inviteTimer !== null) clearTimer(inviteTimer);
      inviteTimer = null;
      return leave('');
    }

    inviteTimer = setTimer(function () {
      refreshInvites().catch(fail);
    }, INVITE_POLL_MS);
    refreshInvites().catch(fail);

    return {
      createSession: createSession,
      joinSession: joinSession,
      joinInvitedSession: joinInvitedSession,
      inviteUser: inviteUser,
      rejectInvite: rejectInvite,
      refreshInvites: refreshInvites,
      suggestTrack: suggestTrack,
      acceptSuggestion: acceptSuggestion,
      rejectSuggestion: rejectSuggestion,
      setQueueMode: setQueueMode,
      kickUser: kickUser,
      leave: leave,
      close: close,
      poll: function () { return runTick(true); },
      getSnapshot: sessionSnapshot,
      setListener: function (listener) {
        onChange = listener || function () {};
        notify(true);
      }
    };
  }

  root.SonarisKVRitmo = {
    create: create,
    parseState: parseState,
    serializeState: serializeState,
    makeInitialState: makeInitialState,
    sessionPlaylistName: sessionPlaylistName,
    outboxPlaylistName: outboxPlaylistName,
    parseOutboxName: parseOutboxName,
    isInternalPlaylist: isInternalPlaylist,
    estimatePosition: estimatePosition,
    encodeInvite: encodeInvite,
    decodeInvite: decodeInvite
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisKVRitmo;
})(typeof globalThis !== 'undefined' ? globalThis : this);
