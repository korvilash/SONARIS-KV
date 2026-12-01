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
    return state;
  }

  function isInternalPlaylist(name) {
    return typeof name === 'string' && name.indexOf(SESSION_PREFIX) === 0;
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
      queue: [],
      playQueue: [],
      invited: [],
      participants: [],
      kicked: []
    };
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
    var onChange = options.onChange || function () {};
    var setTimer = options.setInterval || function (callback, delay) {
      return root.setInterval(callback, delay);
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
    var busy = false;
    var tickPromise = Promise.resolve();
    var disposed = false;
    var lastError = '';
    var accepted = Object.create(null);
    var pending = Object.create(null);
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
      var queueIds = Object.create(null);
      (state.playQueue || []).forEach(function (item) { queueIds[item.trackId] = true; });
      if (state.currentTrack) queueIds[state.currentTrack.trackId] = true;
      var suggestions = state.queue.filter(function (item) {
        var key = suggestionKey(item);
        return item.addedBy !== username && !queueIds[item.trackId] && !accepted[key];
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
        invited: (state.invited || []).slice(),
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
        (snapshot.invited || []).join(','),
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
        var match = (playlists || []).filter(function (playlist) { return playlist.name === name; })[0];
        if (!match) throw new Error('Navidrome no devolvió la playlist "' + name + '".');
        return match.id;
      });
    }

    function createPlaylist(name) {
      return api.createPlaylist(name).then(function (result) {
        var playlist = result && (result.playlist || result);
        if (playlist && playlist.id) return playlist.id;
        return getPlaylistId(name);
      });
    }

    function setPlaylistMeta(id, name, comment) {
      return api.updatePlaylist(id, { name: name, comment: comment, isPublic: true });
    }

    function deletePlaylists(ids) {
      return Promise.all(ids.filter(Boolean).map(function (id) {
        return api.deletePlaylist(id).then(function () {
          return null;
        }, function (error) {
          return error;
        });
      })).then(function (results) {
        return results.filter(Boolean);
      });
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

    function writeHeartbeat(targetSession) {
      targetSession = targetSession || session;
      if (!targetSession || !targetSession.outboxId) return Promise.resolve();
      return setPlaylistMeta(
        targetSession.outboxId,
        targetSession.outboxName,
        JSON.stringify({ ts: Date.now() })
      );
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
        outboxName: outboxPlaylistName(roomId, username)
      };
      state = nextState;
      lastError = '';
      accepted = Object.create(null);
      pending = Object.create(null);
      if (role === 'guest') player.setPlaybackLocked(true);
      startTimers();
      notify(true);
    }

    function refreshInvites() {
      if (disposed || session) return Promise.resolve(sessionSnapshot());
      if (invitesBusy) return invitesPromise;
      invitesBusy = true;
      invitesPromise = api.getPlaylists().then(function (playlists) {
        var candidates = (playlists || []).filter(function (playlist) {
          return playlist && isSessionPlaylistName(playlist.name);
        });
        return Promise.all(candidates.map(function (candidate) {
          return api.getPlaylist(candidate.id).then(function (playlist) {
            var inviteState = parseState(playlist.comment);
            if (!inviteState || inviteState.ended || inviteState.host === username ||
                inviteState.invited.indexOf(username) === -1 ||
                Date.now() - inviteState.positionAt > HOST_TTL_MS) return null;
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
      if (state.invited.indexOf(targetUsername) !== -1) {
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
      nextState.invited.push(targetUsername);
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
        return setPlaylistMeta(playlistId, sessionName, serializeState(initialState));
      }).then(function () {
        return setPlaylistMeta(outboxId, outboxName, JSON.stringify({ ts: Date.now() }));
      }).then(function () {
        bindSession('host', roomId, playlistId, outboxId, initialState);
        return sessionSnapshot();
      }).catch(function (error) {
        return cleanupFailure([outboxId, playlistId], error);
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
      return api.getPlaylists().then(function (playlists) {
        var match = (playlists || []).filter(function (playlist) {
          return playlist.name === playlistName;
        })[0];
        if (!match) throw new Error('No se encontró esa sala en Navidrome.');
        sessionPlaylistId = match.id;
        return api.getPlaylist(sessionPlaylistId);
      }).then(function (playlist) {
        nextState = parseState(playlist.comment);
        if (!nextState || nextState.roomId !== roomId) throw new Error('La sala no contiene un estado Ritmo válido.');
        if (nextState.ended) throw new Error('El anfitrión ya ha cerrado esta sala.');
        if (requireDirectInvite && nextState.invited.indexOf(username) === -1) {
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
          var meta = {};
          try { meta = JSON.parse(playlist.comment || '{}'); } catch (error) { meta = {}; }
          if (typeof meta.ts === 'number' && Date.now() - meta.ts >= 0 &&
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
        return setPlaylistMeta(outboxId, outboxName, JSON.stringify({ ts: Date.now() }));
      }).then(function () {
        bindSession('guest', roomId, sessionPlaylistId, outboxId, nextState);
        return sessionSnapshot();
      }).catch(function (error) {
        if (!outboxId || !cleanupOutbox) throw error;
        return cleanupFailure([outboxId], error);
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

    function hostTick(activeSession) {
      return api.getPlaylists().then(function (playlists) {
        if (session !== activeSession) return [];
        var outboxes = (playlists || []).filter(function (playlist) {
          return parseOutboxName(playlist.name || '', activeSession.roomId) !== null;
        });
        return Promise.all(outboxes.map(function (outbox) {
          return api.getPlaylist(outbox.id).then(function (playlist) {
            return { list: outbox, playlist: playlist };
          });
        }));
      }).then(function (outboxes) {
        if (session !== activeSession) return;
        var now = Date.now();
        var nextState = JSON.parse(JSON.stringify(state));
        var participants = [];
        var newSuggestions = [];
        var clears = [];
        outboxes.forEach(function (entry) {
          var guest = parseOutboxName(entry.list.name || '', activeSession.roomId);
          if (!guest || guest === username) return;
          var meta = {};
          try { meta = JSON.parse(entry.playlist.comment || '{}'); } catch (error) { meta = {}; }
          var previous = nextState.participants.filter(function (item) { return item.user === guest; })[0];
          if (typeof meta.ts === 'number' && now - meta.ts < PARTICIPANT_TTL_MS) {
            participants.push({
              user: guest,
              joinedAt: previous ? previous.joinedAt : meta.ts,
              lastHeartbeat: meta.ts
            });
          }
          (entry.playlist.entry || []).forEach(function (track) {
            if (!track.id) return;
            var suggestion = { trackId: String(track.id), addedBy: guest, addedAt: now };
            var key = suggestionKey(suggestion);
            if (!nextState.queue.some(function (item) { return suggestionKey(item) === key; })) {
              nextState.queue.push(suggestion);
              newSuggestions.push(suggestion);
            }
          });
          var indices = (entry.playlist.entry || []).map(function (_track, index) { return index; });
          if (indices.length) clears.push(api.updatePlaylist(entry.list.id, { songIndexesToRemove: indices }));
        });
        participants.sort(function (a, b) { return a.joinedAt - b.joinedAt; });
        nextState.participants = participants.slice(0, nextState.maxUsers);
        nextState.queue = nextState.queue.slice(-SUGGESTION_LIMIT);
        newSuggestions.forEach(function (item) {
          var key = suggestionKey(item);
          if (!pending[key]) pending[key] = item;
        });
        return Promise.all(clears).then(function () {
          if (session !== activeSession) return;
          var track = player.getCurrentTrack();
          var playback = player.getPlaybackState();
          var queue = player.getQueue();
          var current = track && track.id ? { trackId: String(track.id), addedBy: username, addedAt: now } : null;
          if (current) {
            var attribution = findAttribution(current.trackId, nextState);
            if (attribution) current.addedBy = attribution.addedBy;
          }
          var upcoming = queue.tracks.slice(queue.index + 1);
          nextState.currentTrack = current;
          nextState.isPlaying = Boolean(playback.isPlaying);
          nextState.positionMs = Math.max(0, Number(playback.positionSeconds) || 0) * 1000;
          nextState.positionAt = now;
          nextState.playQueue = upcoming.slice(0, PLAY_QUEUE_LIMIT).map(function (item) {
            var attribution = item && item.id ? findAttribution(String(item.id), nextState) : null;
            return {
              trackId: String(item.id),
              addedBy: attribution ? attribution.addedBy : username
            };
          });
          state = nextState;
          return writeState(nextState, activeSession).then(function () {
            if (session !== activeSession) return;
            lastError = '';
            notify(false);
          });
        });
      });
    }

    function clearPendingFromState(nextState) {
      Object.keys(pending).forEach(function (key) {
        var item = pending[key];
        var found = (nextState.playQueue || []).some(function (queued) {
          return queued.trackId === item.id;
        }) || (nextState.currentTrack && nextState.currentTrack.trackId === item.id);
        if (found) delete pending[key];
      });
    }

    function guestTick(activeSession) {
      return api.getPlaylist(activeSession.sessionPlaylistId).then(function (playlist) {
        if (session !== activeSession) return;
        var nextState = parseState(playlist.comment);
        if (!nextState || nextState.roomId !== activeSession.roomId) throw new Error('La sala dejó de estar disponible.');
        if (nextState.ended) return leave('El anfitrión ha cerrado la sala.');
        if (Date.now() - nextState.positionAt > HOST_TTL_MS) {
          return leave('El anfitrión lleva demasiado tiempo desconectado.');
        }
        if (nextState.kicked.indexOf(username) !== -1) return leave('El anfitrión te ha expulsado de la sala.');
        state = nextState;
        clearPendingFromState(nextState);
        var hostTrackId = nextState.currentTrack && nextState.currentTrack.trackId;
        if (!hostTrackId) {
          player.stop();
          lastError = '';
          notify(false);
          return;
        }
        var local = player.getCurrentTrack();
        var target = estimatePosition(nextState, Date.now()) / 1000;
        var currentPlayback = player.getPlaybackState();
        var needsLoad = !local || String(local.id) !== String(hostTrackId);
        var needsSeek = Math.abs(currentPlayback.positionSeconds - target) > 2;
        var needsPlayChange = currentPlayback.isPlaying !== nextState.isPlaying;
        if (!needsLoad && !needsSeek && !needsPlayChange) {
          lastError = '';
          notify(false);
          return;
        }
        if (needsLoad) {
          return api.getSong(hostTrackId).then(function (track) {
            if (session !== activeSession) return;
            if (!track) throw new Error('No se encontró la canción actual en Navidrome.');
            player.setSynchronizedPlayback(track, api, target, nextState.isPlaying);
          }).then(function () {
            lastError = '';
            notify(false);
          });
        }
        player.setSynchronizedPlayback(local, api, target, nextState.isPlaying);
        lastError = '';
        notify(false);
      });
    }

    function runTick() {
      if (!session) return Promise.resolve();
      if (busy) return tickPromise;
      busy = true;
      var activeSession = session;
      var task = activeSession.role === 'host' ? hostTick(activeSession) : guestTick(activeSession);
      tickPromise = task.catch(function (error) {
        if (session === activeSession) fail(error);
      }).then(function () {
        busy = false;
      });
      return tickPromise;
    }

    function suggestTrack(trackId) {
      if (!session || session.role !== 'guest') {
        return Promise.reject(new Error('Solo los invitados pueden sugerir canciones.'));
      }
      trackId = String(trackId || '');
      if (!trackId) return Promise.reject(new Error('La canción no tiene un identificador de Navidrome.'));
      var key = username + '\u0000' + trackId;
      if (state.queue.some(function (item) { return suggestionKey(item) === key; })) {
        return Promise.reject(new Error('Ya has sugerido esta canción en esta sala.'));
      }
      var existing = pending[key];
      if (existing) return Promise.reject(new Error('La sugerencia ya está pendiente.'));
      return api.getPlaylist(session.outboxId).then(function (playlist) {
        var entries = playlist.entry || [];
        if (entries.some(function (track) { return String(track.id) === trackId; })) {
          throw new Error('La sugerencia ya está pendiente.');
        }
        return api.updatePlaylist(session.outboxId, { songIdsToAdd: [trackId] });
      }).then(function () {
        pending[key] = { id: trackId, title: 'Canción sugerida', artist: '', addedBy: username };
        lastError = '';
        notify(true);
      });
    }

    function acceptSuggestion(item) {
      if (!session || session.role !== 'host' || !item) {
        return Promise.reject(new Error('Solo el anfitrión puede aceptar sugerencias.'));
      }
      var key = suggestionKey(item);
      return api.getSong(item.trackId).then(function (track) {
        if (!track) throw new Error('No se encontró la canción en Navidrome.');
        player.addToQueue(track);
        accepted[key] = true;
        notify(true);
      });
    }

    function leave(reason) {
      if (!session) return Promise.resolve();
      var oldSession = session;
      var oldState = state;
      clearTimers();
      session = null;
      state = null;
      if (oldSession.role === 'guest') player.setPlaybackLocked(false);
      var cleanupErrors = [];
      var work = Promise.resolve();
      if (oldSession.role === 'host' && oldState) {
        oldState = JSON.parse(JSON.stringify(oldState));
        oldState.ended = true;
        work = writeState(oldState, oldSession).then(null, function (error) {
          cleanupErrors.push(error);
        });
      }
      return work.then(function () {
        var outboxIds = [oldSession.outboxId];
        if (oldSession.role !== 'host') {
          return api.deletePlaylist(oldSession.outboxId).then(null, function (error) {
            cleanupErrors.push(error);
          });
        }
        return api.getPlaylists().then(function (playlists) {
          (playlists || []).forEach(function (playlist) {
            if (parseOutboxName(playlist.name || '', oldSession.roomId) !== null &&
                outboxIds.indexOf(playlist.id) === -1) {
              outboxIds.push(playlist.id);
            }
          });
          return Promise.all(outboxIds.map(function (id) {
            return api.deletePlaylist(id).then(null, function (error) {
              cleanupErrors.push(error);
            });
          }));
        }, function (error) {
          cleanupErrors.push(error);
          return api.deletePlaylist(oldSession.outboxId).then(null, function (deleteError) {
            cleanupErrors.push(deleteError);
          });
        });
      }).then(function () {
        if (oldSession.role === 'host') {
          return api.deletePlaylist(oldSession.sessionPlaylistId).then(null, function (error) {
            cleanupErrors.push(error);
          });
        }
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
      refreshInvites: refreshInvites,
      suggestTrack: suggestTrack,
      acceptSuggestion: acceptSuggestion,
      leave: leave,
      close: close,
      poll: runTick,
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
