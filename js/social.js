(function (root) {
  'use strict';

  var PROFILE_PREFIX = '__sonaris_social_v1_profile__';
  var PROTOCOL = 'sonaris-social';
  var VERSION = 1;
  var PROFILE_LIMIT = 4096;
  var PRESENCE_INTERVAL_MS = 10000;
  var ONLINE_WINDOW_MS = 35000;
  var MAX_RELATIONS = 100;

  function profilePlaylistName(username) {
    return PROFILE_PREFIX + encodeURIComponent(username) + '__';
  }

  function isInternalPlaylist(name) {
    return typeof name === 'string' &&
      (name.indexOf(PROFILE_PREFIX) === 0 || name.indexOf('__sonaris_ritmo_v1_') === 0);
  }

  function parseProfile(value) {
    var profile = value;
    if (typeof value === 'string') {
      try { profile = JSON.parse(value); } catch (error) { return null; }
    }
    if (!profile || typeof profile !== 'object' ||
        profile.protocol !== PROTOCOL || profile.version !== VERSION ||
        typeof profile.username !== 'string' || !profile.username ||
        typeof profile.nickname !== 'string' || !profile.nickname ||
        profile.nickname.trim().length < 2 || profile.nickname.length > 24 ||
        /[\u0000-\u001f\u007f]/.test(profile.nickname) ||
        !Array.isArray(profile.friends) || !Array.isArray(profile.requests) ||
        !Array.isArray(profile.removed) ||
        (profile.rejected !== undefined && !Array.isArray(profile.rejected)) ||
        (profile.acked !== undefined && !Array.isArray(profile.acked)) ||
        profile.friends.concat(profile.requests, profile.removed).some(function (item) {
          return typeof item !== 'string' || !item || item.length > 255;
        }) ||
        typeof profile.shareListening !== 'boolean' || typeof profile.lastSeen !== 'number') {
      return null;
    }
    if (profile.listening !== null && (typeof profile.listening !== 'object' ||
        typeof profile.listening.title !== 'string' ||
        typeof profile.listening.artist !== 'string' ||
        typeof profile.listening.album !== 'string' ||
        typeof profile.listening.playing !== 'boolean')) return null;
    if (profile.listening !== null) {
      if (profile.listening.id !== undefined && typeof profile.listening.id !== 'string') return null;
      if (profile.listening.coverArt !== undefined && typeof profile.listening.coverArt !== 'string') return null;
      if (profile.listening.positionSeconds !== undefined && typeof profile.listening.positionSeconds !== 'number') return null;
      if (profile.listening.durationSeconds !== undefined && typeof profile.listening.durationSeconds !== 'number') return null;
    }
    return profile;
  }

  function serializeProfile(profile) {
    var serialized = JSON.stringify(profile);
    var byteLength;
    try { byteLength = unescape(encodeURIComponent(serialized)).length; }
    catch (error) { byteLength = serialized.length * 2; }
    if (byteLength > PROFILE_LIMIT) {
      throw new Error('El perfil social supera el límite de Navidrome.');
    }
    return serialized;
  }

  function create(options) {
    options = options || {};
    var api = options.api;
    var username = options.username || (api && api.username) || '';
    var player = options.player;
    var onChange = options.onChange || function () {};
    var setTimer = options.setInterval || function (callback, delay) {
      return root.setInterval(callback, delay);
    };
    var clearTimer = options.clearInterval || function (id) {
      root.clearInterval(id);
    };
    var profiles = [];
    var profile = null;
    var profileId = null;
    var timer = null;
    var errorMessage = '';
    var disposed = false;
    var writing = Promise.resolve();
    var heartbeats = Object.create(null);

    // Cada equipo tiene su hora: lo fiable es ver, con la nuestra, que el latido cambia.
    function isOnline(record, now) {
      var beat = record.profile.lastSeen;
      var seen = heartbeats[record.username];
      if (!seen) {
        seen = heartbeats[record.username] = {
          beat: beat,
          at: Math.abs(now - beat) < ONLINE_WINDOW_MS ? now : 0
        };
      } else if (seen.beat !== beat) {
        seen.beat = beat;
        seen.at = now;
      }
      return beat > 0 && now - seen.at < ONLINE_WINDOW_MS;
    }

    function profileSnapshot(record, now) {
      var online = isOnline(record, now);
      var isFriend = profile &&
        (profile.friends.indexOf(record.username) !== -1 ||
          record.profile.friends.indexOf(username) !== -1) &&
        profile.removed.indexOf(record.username) === -1 &&
        record.profile.removed.indexOf(username) === -1;
      var rejectedByMe = Boolean(profile && (profile.rejected || []).indexOf(record.username) !== -1);
      return {
        username: record.username,
        nickname: record.profile.nickname,
        online: online,
        lastSeen: record.profile.lastSeen,
        listening: online ? record.profile.listening : null,
        isFriend: Boolean(isFriend),
        requested: Boolean(profile && !isFriend &&
          record.profile.friends.indexOf(username) === -1 &&
          profile.requests.indexOf(record.username) !== -1),
        incomingRequest: Boolean(profile && record.profile.requests.indexOf(username) !== -1 &&
          !isFriend && !rejectedByMe && profile.removed.indexOf(record.username) === -1 &&
          record.profile.removed.indexOf(username) === -1),
        declined: (record.profile.rejected || []).indexOf(username) !== -1,
        restoreFriend: Boolean(profile && profile.removed.indexOf(record.username) !== -1 &&
          record.profile.friends.indexOf(username) !== -1)
      };
    }

    function snapshot() {
      var now = Date.now();
      var users = profiles.filter(function (record) {
        return record.username !== username;
      }).map(function (record) { return profileSnapshot(record, now); });
      return {
        ready: Boolean(profile),
        hasProfile: Boolean(profile),
        username: username,
        profile: profile ? {
          nickname: profile.nickname,
          online: now - profile.lastSeen < ONLINE_WINDOW_MS
        } : null,
        users: users,
        error: errorMessage
      };
    }

    function notify() {
      onChange(snapshot());
    }

    function normalizeNickname(value) {
      if (typeof value !== 'string') throw new Error('Escribe un nick para tu perfil.');
      var nickname = value.trim();
      if (nickname.length < 2 || nickname.length > 24 ||
          /[\u0000-\u001f\u007f]/.test(nickname)) {
        throw new Error('El nick debe tener entre 2 y 24 caracteres.');
      }
      return nickname;
    }

    function readProfilePlaylist(playlist) {
      if (!playlist || playlist.name !== profilePlaylistName(playlist.owner) ||
          !playlist.owner || (playlist.public === false && playlist.owner !== username)) {
        return Promise.resolve(null);
      }
      // La lista de playlists ya trae el comentario; solo se pide aparte si falta.
      var full = playlist.comment ? Promise.resolve(playlist) : api.getPlaylist(playlist.id);
      return full.then(function (fullPlaylist) {
        var parsed = parseProfile(fullPlaylist.comment);
        if (!parsed || parsed.username !== playlist.owner) return null;
        return { id: playlist.id, username: playlist.owner, profile: parsed };
      }).catch(function (error) {
        if (playlist.owner === username) throw error;
        return null;
      });
    }

    // Una lectura empezada antes de un cambio no puede pisarlo al terminar.
    function loadProfiles() {
      var operation = writing.then(readProfiles);
      writing = operation.then(function () {}, function () {});
      return operation;
    }

    function readProfiles() {
      return api.getPlaylists().then(function (playlists) {
        var candidates = (playlists || []).filter(function (playlist) {
          return playlist && typeof playlist.name === 'string' &&
            playlist.name.indexOf(PROFILE_PREFIX) === 0;
        });
        return Promise.all(candidates.map(readProfilePlaylist));
      }).then(function (records) {
        profiles = records.filter(Boolean);
        var ownRecords = profiles.filter(function (record) {
          return record.username === username;
        });
        if (ownRecords.length > 1) {
          throw new Error('Hay más de un perfil social asociado a esta cuenta.');
        }
        profile = ownRecords.length ? ownRecords[0].profile : null;
        profileId = ownRecords.length ? ownRecords[0].id : null;
        if (profile) profile.shareListening = true;
        profiles.forEach(function (record) {
          record.profile.shareListening = true;
        });
        errorMessage = '';
        return settleRemovals().then(function () {
          notify();
          if (profile) startPresence();
          return snapshot();
        });
      });
    }

    // Una eliminación se confirma en los dos perfiles y después se olvida: así ninguno
    // queda escondido para el otro y cualquiera puede volver a pedir amistad.
    function settleRemovals() {
      if (!profile || !profileId) return Promise.resolve();
      var next = JSON.parse(JSON.stringify(profile));
      next.acked = next.acked || [];
      profiles.forEach(function (record) {
        var other = record.username;
        if (other === username) return;
        var removedMe = record.profile.removed.indexOf(username) !== -1;
        var without = function (list) {
          return list.filter(function (item) { return item !== other; });
        };
        if (removedMe && next.acked.indexOf(other) === -1) {
          next.friends = without(next.friends);
          next.requests = without(next.requests);
          next.acked = next.acked.concat(other).slice(-MAX_RELATIONS);
        } else if (!removedMe) {
          next.acked = without(next.acked);
        }
        if ((record.profile.acked || []).indexOf(username) !== -1) {
          next.removed = without(next.removed);
        }
      });
      if (JSON.stringify(next.acked) === JSON.stringify(profile.acked || []) &&
          next.removed.length === profile.removed.length) return Promise.resolve();
      return api.updatePlaylist(profileId, {
        comment: serializeProfile(next),
        isPublic: true
      }).then(function () {
        profile = next;
        profiles.forEach(function (record) {
          if (record.username === username) record.profile = next;
        });
      });
    }

    function enqueueWrite(update) {
      var operation = writing.then(function () {
        if (disposed) throw new Error('La conexión social se ha cerrado.');
        if (!profile || !profileId) throw new Error('Primero crea tu perfil social.');
        var next = JSON.parse(JSON.stringify(profile));
        update(next);
        return api.updatePlaylist(profileId, {
          comment: serializeProfile(next),
          isPublic: true
        }).then(function () {
          profile = next;
          profiles.forEach(function (record) {
            if (record.username === username) record.profile = next;
          });
          errorMessage = '';
          notify();
          return snapshot();
        });
      });
      writing = operation.then(function () {}, function () {});
      return operation;
    }

    function publishPresence() {
      if (!profile) return Promise.resolve();
      return enqueueWrite(function (next) {
        next.lastSeen = Date.now();
        next.shareListening = true;
        var track = player && player.getCurrentTrack ? player.getCurrentTrack() : null;
        var playback = player && player.getPlaybackState ? player.getPlaybackState() : {};
        next.listening = track ? {
          id: String(track.id || '').slice(0, 200),
          title: String(track.title || 'Canción sin título').slice(0, 200),
          artist: String(track.artist || '').slice(0, 200),
          album: String(track.album || '').slice(0, 200),
          playing: Boolean(playback && playback.isPlaying),
          coverArt: String(track.coverArt || track.albumId || '').slice(0, 200),
          positionSeconds: Math.max(0, Number(playback && playback.positionSeconds) || 0),
          durationSeconds: Math.max(0, Number(playback && playback.durationSeconds) || Number(track.duration) || 0)
        } : null;
      });
    }

    function startPresence() {
      if (timer !== null || disposed) return;
      timer = setTimer(function () {
        function report(error) {
          errorMessage = error && error.message ? error.message : String(error);
          notify();
        }
        loadProfiles().catch(report).then(publishPresence).catch(report);
      }, PRESENCE_INTERVAL_MS);
      publishPresence().catch(function (error) {
        errorMessage = error && error.message ? error.message : String(error);
        notify();
      });
    }

    function ensureUniqueNickname(nickname, excludedUsername) {
      var normalized = nickname.toLowerCase();
      var duplicate = profiles.some(function (record) {
        return record.username !== excludedUsername &&
          record.profile.nickname.toLowerCase() === normalized;
      });
      if (duplicate) throw new Error('Ese nick ya está en uso en este servidor.');
    }

    function createProfile(value) {
      var nickname;
      try {
        nickname = normalizeNickname(value);
        ensureUniqueNickname(nickname);
      } catch (error) {
        return Promise.reject(error);
      }
      if (profile) return Promise.reject(new Error('Esta cuenta ya tiene un perfil social.'));
      var initial = {
        protocol: PROTOCOL,
        version: VERSION,
        username: username,
        nickname: nickname,
        friends: [],
        requests: [],
        removed: [],
        shareListening: true,
        listening: null,
        lastSeen: Date.now()
      };
      var name = profilePlaylistName(username);
      return api.createPlaylist(name, [], serializeProfile(initial)).then(function (result) {
        var created = result && (result.playlist || result);
        if (created && created.id) return created.id;
        return api.getPlaylists().then(function (playlists) {
          var own = (playlists || []).filter(function (playlist) {
            return playlist.name === name && playlist.owner === username;
          })[0];
          if (!own) throw new Error('Navidrome no encontró el perfil que se acaba de crear.');
          return own.id;
        });
      }).then(function (id) {
        profileId = id;
        return api.updatePlaylist(id, {
          comment: serializeProfile(initial),
          isPublic: true
        }).then(function () {
          return id;
        }, function (error) {
          return api.deletePlaylist(id).then(function () {
            profileId = null;
            throw error;
          }, function (cleanupError) {
            throw new Error((error.message || String(error)) +
              ' No se pudo limpiar la playlist de perfil: ' +
              (cleanupError.message || String(cleanupError)));
          });
        });
      }).then(function () {
        profile = initial;
        profiles.push({ id: profileId, username: username, profile: initial });
        errorMessage = '';
        notify();
        startPresence();
        return snapshot();
      });
    }

    function updateRelationList(listName, targetUsername, shouldAdd) {
      if (typeof targetUsername !== 'string' || !targetUsername ||
          targetUsername === username) {
        return Promise.reject(new Error('El perfil seleccionado no es válido.'));
      }
      var target = profiles.filter(function (record) {
        return record.username === targetUsername;
      })[0];
      if (!target) return Promise.reject(new Error('No se encontró ese perfil en este servidor.'));
      return enqueueWrite(function (next) {
        var alreadyPresent = next[listName].indexOf(targetUsername) !== -1;
        if (alreadyPresent === shouldAdd) return;
        if (shouldAdd && next[listName].length >= MAX_RELATIONS) {
          throw new Error('Se alcanzó el límite de perfiles relacionados.');
        }
        if (shouldAdd) next[listName].push(targetUsername);
        else next[listName] = next[listName].filter(function (item) {
          return item !== targetUsername;
        });
      });
    }

    function requestFriend(targetUsername) {
      var target = profiles.filter(function (record) {
        return record.username === targetUsername;
      })[0];
      if (!target) {
        return Promise.reject(new Error('No se puede enviar una solicitud a ese perfil.'));
      }
      var removedMe = target.profile.removed.indexOf(username) !== -1;
      var isFriend = (profile.friends.indexOf(targetUsername) !== -1 ||
        target.profile.friends.indexOf(username) !== -1) &&
        profile.removed.indexOf(targetUsername) === -1 &&
        target.profile.removed.indexOf(username) === -1;
      if (isFriend) {
        return Promise.reject(new Error('Ese perfil ya está en tu lista de amigos.'));
      }
      return enqueueWrite(function (next) {
        next.removed = next.removed.filter(function (item) { return item !== targetUsername; });
        next.rejected = (next.rejected || []).filter(function (item) { return item !== targetUsername; });
        if (removedMe) {
          next.friends = next.friends.filter(function (item) { return item !== targetUsername; });
          next.acked = (next.acked || []).filter(function (item) { return item !== targetUsername; })
            .concat(targetUsername).slice(-MAX_RELATIONS);
        }
        // Si ya te lo había pedido (o ya te tiene), quedáis como amigos.
        if (!removedMe && (target.profile.friends.indexOf(username) !== -1 ||
            target.profile.requests.indexOf(username) !== -1)) {
          if (next.friends.indexOf(targetUsername) === -1) {
            if (next.friends.length >= MAX_RELATIONS) {
              throw new Error('Se alcanzó el límite de perfiles relacionados.');
            }
            next.friends.push(targetUsername);
          }
          next.requests = next.requests.filter(function (item) { return item !== targetUsername; });
          return;
        }
        if (next.requests.indexOf(targetUsername) === -1) {
          if (next.requests.length >= MAX_RELATIONS) {
            throw new Error('Se alcanzó el límite de perfiles relacionados.');
          }
          next.requests.push(targetUsername);
        }
      });
    }

    function cancelRequest(targetUsername) {
      return updateRelationList('requests', targetUsername, false);
    }

    function acceptRequest(targetUsername) {
      var target = profiles.filter(function (record) {
        return record.username === targetUsername;
      })[0];
      if (!target || target.profile.requests.indexOf(username) === -1 ||
          target.profile.removed.indexOf(username) !== -1) {
        return Promise.reject(new Error('No hay una solicitud pendiente de ese perfil.'));
      }
      return enqueueWrite(function (next) {
        if (next.friends.indexOf(targetUsername) === -1) next.friends.push(targetUsername);
        if (next.friends.length > MAX_RELATIONS) {
          throw new Error('Se alcanzó el límite de perfiles relacionados.');
        }
        next.removed = next.removed.filter(function (item) { return item !== targetUsername; });
      });
    }

    function rejectRequest(targetUsername) {
      var target = profiles.filter(function (record) {
        return record.username === targetUsername;
      })[0];
      if (!target || target.profile.requests.indexOf(username) === -1) {
        return Promise.reject(new Error('No hay una solicitud pendiente de ese perfil.'));
      }
      return enqueueWrite(function (next) {
        var rejected = (next.rejected || []).filter(function (item) { return item !== targetUsername; });
        rejected.push(targetUsername);
        next.rejected = rejected.slice(-MAX_RELATIONS);
      });
    }

    function removeFriend(targetUsername) {
      var target = profiles.filter(function (record) {
        return record.username === targetUsername;
      })[0];
      if (!target || (profile.friends.indexOf(targetUsername) === -1 &&
          target.profile.friends.indexOf(username) === -1)) {
        return Promise.reject(new Error('Ese perfil no está en tu lista de amigos.'));
      }
      return enqueueWrite(function (next) {
        next.friends = next.friends.filter(function (item) { return item !== targetUsername; });
        next.requests = next.requests.filter(function (item) { return item !== targetUsername; });
        if (next.removed.indexOf(targetUsername) === -1) {
          if (next.removed.length >= MAX_RELATIONS) {
            throw new Error('Se alcanzó el límite de perfiles relacionados.');
          }
          next.removed.push(targetUsername);
        }
      });
    }

    function updateNickname(value) {
      var nickname;
      try {
        nickname = normalizeNickname(value);
        ensureUniqueNickname(nickname, username);
      } catch (error) {
        return Promise.reject(error);
      }
      return enqueueWrite(function (next) {
        next.nickname = nickname;
      });
    }

    function close() {
      disposed = true;
      if (timer !== null) clearTimer(timer);
      timer = null;
      if (!profile || !profileId) return Promise.resolve();
      var next = JSON.parse(JSON.stringify(profile));
      next.lastSeen = 0;
      next.listening = null;
      return writing.then(function () {
        return api.updatePlaylist(profileId, {
          comment: serializeProfile(next),
          isPublic: true
        });
      });
    }

    return {
      initialize: loadProfiles,
      refresh: loadProfiles,
      createProfile: createProfile,
      requestFriend: requestFriend,
      cancelRequest: cancelRequest,
      acceptRequest: acceptRequest,
      rejectRequest: rejectRequest,
      removeFriend: removeFriend,
      updateNickname: updateNickname,
      publishPresence: publishPresence,
      close: close,
      getSnapshot: snapshot,
      setListener: function (listener) {
        onChange = listener || function () {};
        notify();
      }
    };
  }

  root.SonarisKVSocial = {
    create: create,
    parseProfile: parseProfile,
    serializeProfile: serializeProfile,
    profilePlaylistName: profilePlaylistName,
    isInternalPlaylist: isInternalPlaylist
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisKVSocial;
})(typeof globalThis !== 'undefined' ? globalThis : this);
