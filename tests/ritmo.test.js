const test = require('node:test');
const assert = require('node:assert/strict');
const Ritmo = require('../js/ritmo.js');
const Social = require('../js/social.js');

function createServerApi(username, server) {
  const playlists = server.playlists;
  return {
    username,
    serverUrl: 'https://music.example.test',
    createPlaylist(name) {
      const playlist = {
        id: 'playlist-' + (++server.nextId),
        name,
        owner: username,
        comment: '',
        public: false,
        entry: []
      };
      playlists.push(playlist);
      return Promise.resolve({ playlist });
    },
    getPlaylists() {
      return Promise.resolve(playlists.filter((playlist) => playlist.owner === username || playlist.public));
    },
    getPlaylist(id) {
      const playlist = playlists.find((candidate) => candidate.id === id);
      if (!playlist) return Promise.reject(new Error('Playlist missing'));
      if (playlist.owner !== username && !playlist.public &&
          !(server.admins || []).includes(username)) {
        return Promise.reject(new Error('User is not authorized for the given operation'));
      }
      return Promise.resolve({
        id: playlist.id,
        name: playlist.name,
        owner: playlist.owner,
        comment: playlist.comment,
        entry: playlist.entry.slice()
      });
    },
    updatePlaylist(id, changes) {
      const playlist = playlists.find((candidate) => candidate.id === id);
      if (!playlist) return Promise.reject(new Error('Playlist missing'));
      server.updates = server.updates || [];
      server.updates.push({ actor: username, id, owner: playlist.owner, changes });
      if (playlist.owner !== username && !(server.admins || []).includes(username)) {
        server.authorizationFailures = (server.authorizationFailures || 0) + 1;
        return Promise.reject(new Error('User is not authorized for the given operation'));
      }
      if (changes.name !== undefined) playlist.name = changes.name;
      if (changes.comment !== undefined) playlist.comment = changes.comment;
      if (changes.isPublic !== undefined) playlist.public = changes.isPublic;
      (changes.songIdsToAdd || []).forEach((trackId) => {
        playlist.entry.push({ id: trackId, title: 'Track ' + trackId });
      });
      (changes.songIndexesToRemove || []).slice().sort((a, b) => b - a).forEach((index) => {
        playlist.entry.splice(index, 1);
      });
      return Promise.resolve();
    },
    deletePlaylist(id) {
      const index = playlists.findIndex((playlist) => playlist.id === id);
      if (index >= 0 && playlists[index].owner !== username &&
          !(server.admins || []).includes(username)) {
        server.authorizationFailures = (server.authorizationFailures || 0) + 1;
        return Promise.reject(new Error('User is not authorized for the given operation'));
      }
      if (index >= 0) playlists.splice(index, 1);
      return Promise.resolve();
    },
    getSong(id) {
      return Promise.resolve({ id, title: 'Track ' + id, duration: 180 });
    }
  };
}

function createPlayer() {
  return {
    locked: false,
    current: null,
    queue: [],
    playing: false,
    positionSeconds: 0,
    setPlaybackLocked(value) { this.locked = value; },
    getCurrentTrack() { return this.current; },
    getPlaybackState() {
      return { isPlaying: this.playing, positionSeconds: this.positionSeconds };
    },
    getQueue() {
      return { tracks: this.queue, index: this.current ? this.queue.indexOf(this.current) : -1 };
    },
    addToQueue(track) { this.queue.push(track); },
    insertNext(track) {
      const currentIndex = this.current ? this.queue.indexOf(this.current) : -1;
      this.queue.splice(currentIndex + 1, 0, track);
    },
    setSynchronizedPlayback(track, _api, position, playing, upcomingTracks) {
      this.current = track;
      this.positionSeconds = position;
      this.playing = playing;
      this.queue = [track].concat(upcomingTracks || []);
    },
    setSynchronizedQueue(tracks) {
      this.current = null;
      this.queue = tracks.slice();
      this.playing = false;
    },
    stop() { this.current = null; this.queue = []; this.playing = false; }
  };
}

function serviceOptions(api, player) {
  return {
    api,
    player,
    setInterval() { return {}; },
    clearInterval() {},
    setTimeout(callback) { callback(); }
  };
}

test('Ritmo uses its own playlist namespace and versioned state format', () => {
  const initial = Ritmo.makeInitialState('a3f01c7d', 'host', 'Sala');
  assert.equal(initial.protocol, 'sonaris-ritmo');
  assert.equal(initial.version, 1);
  assert.equal(initial.queueMode, 'requests');
  assert.equal(Ritmo.sessionPlaylistName(initial.roomId), '__sonaris_ritmo_v1_a3f01c7d__');
  assert.equal(Ritmo.outboxPlaylistName(initial.roomId, 'guest'),
    '__sonaris_ritmo_v1_a3f01c7d_from_guest__');
  assert.equal(Ritmo.parseOutboxName('__sonaris_ritmo_v1_a3f01c7d_from_guest__',
    initial.roomId), 'guest');
  assert.equal(Ritmo.isInternalPlaylist('__sonaris_ritmo_v1_a3f01c7d__'), true);
  assert.equal(Ritmo.isInternalPlaylist('__psyorbit_a3f01c7d__'), false);
  assert.deepEqual(Ritmo.parseState(Ritmo.serializeState(initial)), initial);
  assert.equal(Ritmo.estimatePosition({
    isPlaying: true,
    positionMs: 12000,
    positionAt: 1000
  }, 3000), 14000);
  assert.equal(Ritmo.parseState({ ...initial, version: 2 }), null);
  assert.equal(Ritmo.parseState({ ...initial, protocol: 'psysonic-orbit' }), null);
});

test('Ritmo invitations use a Sonaris-specific format and reject other protocols', () => {
  const invitation = Ritmo.encodeInvite('https://music.example.test/', 'a3f01c7d');
  assert.match(invitation, /^sonaris-ritmo1-/);
  assert.deepEqual(Ritmo.decodeInvite(invitation, 'https://music.example.test'), {
    roomId: 'a3f01c7d'
  });
  assert.throws(() => Ritmo.decodeInvite(invitation, 'https://other.example.test'), /otra dirección/);
  assert.deepEqual(Ritmo.decodeInvite('A3F01C7D', 'https://music.example.test'), { roomId: 'a3f01c7d' });
  assert.throws(() => Ritmo.decodeInvite('psysonic2-a3f01c7d', 'https://music.example.test'),
    /invitación de Sonaris/);
});

test('host and guest share public playlists and synchronize approved suggestions', async () => {
  const server = { playlists: [], nextId: 0 };
  const hostPlayer = createPlayer();
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), hostPlayer));
  const session = await host.createSession('Sala de prueba');
  assert.equal(session.role, 'host');
  assert.equal(server.playlists.length, 2);
  assert.ok(server.playlists.every((playlist) => playlist.public));
  const state = JSON.parse(server.playlists.find((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(session.sessionId)).comment);
  assert.equal(state.protocol, 'sonaris-ritmo');
  assert.equal(state.version, 1);
  assert.equal(state.host, 'host');
  assert.deepEqual(state.playlistIds, server.playlists.map((playlist) => playlist.id));

  const guestPlayer = createPlayer();
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), guestPlayer));
  await guest.joinSession(session.sessionId);
  assert.equal(guestPlayer.locked, true);
  await guest.suggestTrack('track-1');
  const outbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  assert.deepEqual(outbox.entry.map((track) => track.id), ['track-1']);
  await host.poll();
  const suggestion = host.getSnapshot().suggestions[0];
  assert.equal(suggestion.trackId, 'track-1');
  await host.acceptSuggestion(suggestion);
  hostPlayer.current = hostPlayer.queue[0];
  hostPlayer.playing = true;
  await host.poll();
  await guest.poll();
  assert.equal(guestPlayer.current.id, 'track-1');
  assert.equal(guestPlayer.playing, true);

  await guest.close();
  assert.equal(guestPlayer.locked, false);
  await host.close();
  assert.equal(server.playlists.length, 0);
});

test('accepted requests are inserted immediately after the current track without interrupting playback', async () => {
  const server = { playlists: [], nextId: 0 };
  const hostPlayer = createPlayer();
  const current = { id: 'current', title: 'Current', duration: 180 };
  const later = { id: 'later', title: 'Later', duration: 180 };
  hostPlayer.current = current;
  hostPlayer.queue = [current, later];
  hostPlayer.playing = true;
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), hostPlayer));
  const session = await host.createSession('Prioridad');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await guest.suggestTrack('requested');
  await host.poll();
  await host.acceptSuggestion(host.getSnapshot().suggestions[0]);

  assert.equal(hostPlayer.current.id, 'current');
  assert.equal(hostPlayer.playing, true);
  assert.deepEqual(hostPlayer.queue.map((track) => track.id), ['current', 'requested', 'later']);
  await guest.close();
  await host.close();
});

test('open queue mode is host-controlled, synchronized, and auto-inserts guest tracks next', async () => {
  const server = { playlists: [], nextId: 0 };
  const hostPlayer = createPlayer();
  const current = { id: 'current', title: 'Current', duration: 180 };
  const later = { id: 'later', title: 'Later', duration: 180 };
  hostPlayer.current = current;
  hostPlayer.queue = [current, later];
  hostPlayer.playing = true;
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), hostPlayer));
  const session = await host.createSession('Cola abierta');
  await host.inviteUser('guest');
  const guestPlayer = createPlayer();
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), guestPlayer));
  await guest.joinInvitedSession(session.sessionId);

  await host.setQueueMode('open');
  assert.equal(host.getSnapshot().queueMode, 'open');
  assert.equal(JSON.parse(server.playlists.find((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(session.sessionId)).comment).queueMode, 'open');
  await guest.poll();
  assert.equal(guest.getSnapshot().queueMode, 'open');
  await assert.rejects(guest.setQueueMode('requests'), /Solo el anfitrión/);
  await guest.suggestTrack('open-track');
  await host.poll();

  assert.deepEqual(hostPlayer.queue.map((track) => track.id), ['current', 'open-track', 'later']);
  assert.equal(hostPlayer.current.id, 'current');
  assert.equal(host.getSnapshot().suggestions.length, 0);
  await guest.poll();
  assert.equal(guest.getSnapshot().playQueue[0].trackId, 'open-track');
  assert.deepEqual(guestPlayer.queue.map((track) => track.id), ['current', 'open-track', 'later']);
  await host.setQueueMode('requests');
  await guest.poll();
  assert.equal(guest.getSnapshot().queueMode, 'requests');
  await guest.close();
  await host.close();
});

test('only the host can reject pending requests and rejection is synchronized to the requester', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Rechazo');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await guest.suggestTrack('declined');
  await host.poll();
  const suggestion = host.getSnapshot().suggestions[0];

  await assert.rejects(guest.rejectSuggestion(suggestion), /Solo el anfitrión/);
  await host.rejectSuggestion(suggestion);
  assert.equal(host.getSnapshot().suggestions.length, 0);
  await guest.poll();
  assert.equal(guest.getSnapshot().pending.length, 0);
  await guest.close();
  await host.close();
});

test('guest can repeat a track request while simultaneous duplicate submissions are blocked', async () => {
  const server = { playlists: [], nextId: 0 };
  const hostPlayer = createPlayer();
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), hostPlayer));
  const session = await host.createSession('Sin duplicados');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);

  const results = await Promise.allSettled([
    guest.suggestTrack('once'),
    guest.suggestTrack('once'),
    guest.suggestTrack('twice')
  ]);
  assert.equal(results.filter((result) => result.status === 'fulfilled').length, 2);
  await guest.suggestTrack('once');
  const outbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  assert.deepEqual(outbox.entry.map((track) => track.id), ['once', 'twice', 'once']);
  const outboxMeta = JSON.parse(outbox.comment);
  assert.equal(outboxMeta.requests.length, 3);
  assert.equal(new Set(outboxMeta.requests.map((request) => request.requestId)).size, 3);
  await host.poll();
  const repeated = host.getSnapshot().suggestions.filter((item) => item.trackId === 'once');
  assert.equal(repeated.length, 2);
  assert.notEqual(repeated[0].requestId, repeated[1].requestId);
  await host.acceptSuggestion(repeated[0]);
  await host.acceptSuggestion(repeated[1]);
  assert.deepEqual(hostPlayer.queue.map((track) => track.id), ['once', 'once']);
  await host.poll();
  assert.equal(host.getSnapshot().suggestions.filter((item) => item.trackId === 'once').length, 0);
  await guest.close();
  await host.close();
});

test('host playback and authorized request handling work for all Navidrome admin role combinations', async () => {
  const scenarios = [
    { name: 'admin host and normal participant', admins: ['host'], participants: ['guest1'] },
    { name: 'normal host and admin participant', admins: ['guest1'], participants: ['guest1'] },
    { name: 'admin host and multiple normal participants', admins: ['host'], participants: ['guest1', 'guest2'] },
    { name: 'normal host and mixed participants', admins: ['guest2'], participants: ['guest1', 'guest2'] }
  ];

  for (const scenario of scenarios) {
    const server = { playlists: [], nextId: 0, admins: scenario.admins };
    const hostPlayer = createPlayer();
    const hostTrack = { id: 'host-track', title: 'Host track', duration: 180 };
    hostPlayer.current = hostTrack;
    hostPlayer.queue = [hostTrack];
    hostPlayer.playing = true;
    const host = Ritmo.create(serviceOptions(createServerApi('host', server), hostPlayer));
    const session = await host.createSession(scenario.name);
    const guests = [];

    for (const username of scenario.participants) {
      await host.inviteUser(username);
      const guestPlayer = createPlayer();
      guestPlayer.current = { id: username + '-private-track', title: 'Private track', duration: 180 };
      guestPlayer.queue = [guestPlayer.current];
      guestPlayer.playing = true;
      const guest = Ritmo.create(serviceOptions(createServerApi(username, server), guestPlayer));
      await guest.joinInvitedSession(session.sessionId);
      assert.equal(guestPlayer.current, null, scenario.name + ': joining stops independent playback');
      guests.push({ username, guest, player: guestPlayer });
    }

    for (const entry of guests) {
      await entry.guest.suggestTrack(entry.username + '-accepted');
      await entry.guest.suggestTrack(entry.username + '-rejected');
    }
    await host.poll();
    const suggestions = host.getSnapshot().suggestions;
    assert.equal(suggestions.length, guests.length * 2, scenario.name + ': host sees each request');
    await host.acceptSuggestion(suggestions[0]);
    for (const suggestion of suggestions.slice(1)) await host.rejectSuggestion(suggestion);
    await host.poll();

    for (const entry of guests) {
      await entry.guest.poll();
      assert.equal(entry.player.current.id, 'host-track', scenario.name + ': guest follows host track');
      assert.equal(entry.player.playing, true, scenario.name + ': guest follows host playback state');
      assert.equal(entry.guest.getSnapshot().pending.length, 0,
        scenario.name + ': accepted/rejected requests are acknowledged');
      const outbox = server.playlists.find((playlist) =>
        playlist.name === Ritmo.outboxPlaylistName(session.sessionId, entry.username));
      assert.deepEqual(outbox.entry, [], scenario.name + ': owner cleans their own request outbox');
      assert.deepEqual(JSON.parse(outbox.comment).requests || [], []);
      assert.equal(server.updates.some((update) =>
        update.actor === 'host' && update.owner === entry.username), false,
      scenario.name + ': host never writes another user playlist');
    }
    assert.equal(server.authorizationFailures || 0, 0, scenario.name + ': no unauthorized Navidrome operations');
    for (const entry of guests) await entry.guest.close();
    await host.close();
  }
});

test('host receives a direct guest suggestion even if the guest heartbeat is stale', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala directa');

  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId).catch(() => null);

  // Direct manual invitation state is validated through the public session state.
  await host.inviteUser('guest');
  await guest.joinInvitedSession(session.sessionId);
  await guest.suggestTrack('track-direct');

  const outbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  outbox.comment = JSON.stringify({
    protocol: 'sonaris-ritmo',
    version: 1,
    roomId: session.sessionId,
    user: 'guest',
    ts: Date.now() - 60000
  });

  await host.poll();
  const suggestion = host.getSnapshot().suggestions[0];
  assert.equal(suggestion.trackId, 'track-direct');
  assert.equal(suggestion.addedBy, 'guest');
});

test('closing the host room deletes its own playlists and guests clean their outboxes', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala que se cerrará');
  await host.inviteUser('guest');

  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await host.poll();
  const registeredState = JSON.parse(server.playlists.find((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(session.sessionId)).comment);
  const guestOutbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  assert.ok(registeredState.playlistIds.includes(guestOutbox.id));
  guestOutbox.name = 'renamed temporary outbox';

  assert.equal(server.playlists.length >= 3, true);
  await host.close();
  assert.deepEqual(server.playlists.map((playlist) => playlist.owner), ['guest']);
  await guest.poll();
  assert.deepEqual(server.playlists, []);
});

test('host automatically closes the room when the last guest leaves', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala con salida automática');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await host.poll();
  assert.deepEqual(host.getSnapshot().participants.map((participant) => participant.user), ['guest']);

  await guest.close();
  await host.poll();

  assert.equal(host.getSnapshot().active, false);
  assert.deepEqual(server.playlists, []);
});

test('an administrator removes every room playlist when the host closes the room', async () => {
  const server = { playlists: [], nextId: 0, admins: ['host'] };
  const hostApi = createServerApi('host', server);
  const host = Ritmo.create(Object.assign(
    serviceOptions(hostApi, createPlayer()),
    { canDeleteOtherPlaylists: () => true }
  ));
  const session = await host.createSession('Sala con limpieza de administrador');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await host.poll();

  await host.close();

  assert.deepEqual(server.playlists, []);
});

test('host closes stale empty rooms and the returning owner cleans its orphaned outbox', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala con invitado desconectado');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  await host.poll();
  const guestOutbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  const meta = JSON.parse(guestOutbox.comment);
  meta.ts = Date.now() - 60000;
  guestOutbox.comment = JSON.stringify(meta);

  await host.poll();

  assert.equal(host.getSnapshot().active, false);
  assert.deepEqual(server.playlists.map((playlist) => playlist.owner), ['guest']);
  const returningGuest = Ritmo.create(serviceOptions(
    createServerApi('guest', server), createPlayer()
  ));
  await returningGuest.refreshInvites();
  assert.deepEqual(server.playlists, []);
  await returningGuest.close();
});

test('a participant removes every room outbox by session metadata without touching personal playlists', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala con buzones duplicados');
  await host.inviteUser('guest');
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);
  const outbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest'));
  outbox.name = 'renamed temporary outbox';
  const duplicate = {
    id: 'duplicate-guest-outbox',
    name: 'another renamed outbox',
    owner: 'guest',
    comment: JSON.stringify({
      protocol: 'sonaris-ritmo',
      version: 1,
      roomId: session.sessionId,
      user: 'guest',
      ts: Date.now()
    }),
    public: true,
    entry: []
  };
  const personal = {
    id: 'guest-personal',
    name: 'Personal playlist',
    owner: 'guest',
    comment: '',
    public: false,
    entry: []
  };
  server.playlists.push(duplicate, personal);

  await guest.close();

  assert.deepEqual(server.playlists.map((playlist) => playlist.id).sort(),
    ['guest-personal', 'playlist-1', 'playlist-2']);
  await host.close();
  assert.deepEqual(server.playlists.map((playlist) => playlist.id), ['guest-personal']);
});

test('each participant removes only their own playlists when Navidrome restricts deletion by owner', async () => {
  const server = { playlists: [], nextId: 0 };
  const deletionLog = [];
  const successfulDeletionIds = new Set();
  function ownerRestrictedApi(username) {
    const api = createServerApi(username, server);
    const deletePlaylist = api.deletePlaylist;
    api.deletePlaylist = (id) => {
      deletionLog.push({ owner: username, id });
      const playlist = server.playlists.find((candidate) => candidate.id === id);
      if (playlist && playlist.owner !== username) {
        return Promise.reject(Object.assign(new Error('playlist belongs to another user'), {
          subsonicCode: 50
        }));
      }
      return deletePlaylist(id).then(() => successfulDeletionIds.add(id));
    };
    return api;
  }
  const host = Ritmo.create(serviceOptions(ownerRestrictedApi('host'), createPlayer()));
  const session = await host.createSession('Sala con varios usuarios');
  const guests = [];

  for (const username of ['guest1', 'guest2', 'guest3']) {
    await host.inviteUser(username);
    const guest = Ritmo.create(serviceOptions(ownerRestrictedApi(username), createPlayer()));
    await guest.joinInvitedSession(session.sessionId);
    guests.push(guest);
  }
  await host.poll();

  assert.equal(server.playlists.length, 5);
  assert.deepEqual(
    server.playlists.map((playlist) => playlist.owner).sort(),
    ['guest1', 'guest2', 'guest3', 'host', 'host']
  );
  const guestTwoOutbox = server.playlists.find((playlist) =>
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'guest2'));
  guestTwoOutbox.name = 'renamed Ritmo outbox';
  const playlistOwners = Object.fromEntries(server.playlists.map((playlist) =>
    [playlist.id, playlist.owner]));

  await host.close();
  assert.equal(server.playlists.length, 3);

  for (const guest of guests) await guest.poll();

  assert.deepEqual(server.playlists, []);
  assert.equal(successfulDeletionIds.size, 5);
  assert.ok(deletionLog.every((entry) => typeof entry.id === 'string' && entry.id.length > 0));
  assert.ok(deletionLog.every((entry) => playlistOwners[entry.id] === entry.owner));
});

test('Ritmo retries transient deletion failures and verifies all playlist IDs are gone', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('host', server);
  const deletePlaylist = api.deletePlaylist;
  const getPlaylists = api.getPlaylists;
  const attempts = Object.create(null);
  let listFailure = true;
  api.getPlaylists = () => {
    if (listFailure) {
      listFailure = false;
      return Promise.reject(new Error('lectura interrumpida'));
    }
    return getPlaylists();
  };
  api.deletePlaylist = (id) => {
    attempts[id] = (attempts[id] || 0) + 1;
    if (attempts[id] <= 4) return Promise.reject(new Error('conexión interrumpida'));
    return deletePlaylist(id);
  };
  const host = Ritmo.create(serviceOptions(api, createPlayer()));
  await host.createSession('Sala con reintento');
  listFailure = true;
  await host.close();

  assert.ok(Object.keys(attempts).some((id) => attempts[id] === 5));
  assert.equal(listFailure, false);
  assert.deepEqual(server.playlists, []);
});

test('simultaneous room closure lets each non-admin delete only their own playlists', async () => {
  const server = { playlists: [], nextId: 0 };
  const ownersById = new Map();
  function restrictedApi(username) {
    const api = createServerApi(username, server);
    const createPlaylist = api.createPlaylist;
    const deletePlaylist = api.deletePlaylist;
    api.createPlaylist = (name) => createPlaylist(name).then((result) => {
      ownersById.set(result.playlist.id, username);
      return result;
    });
    api.deletePlaylist = (id) => {
      const owner = ownersById.get(id);
      if (owner !== username) {
        return Promise.reject(Object.assign(new Error('User is not authorized'), {
          subsonicCode: 50
        }));
      }
      return deletePlaylist(id);
    };
    return api;
  }
  const host = Ritmo.create(serviceOptions(restrictedApi('host'), createPlayer()));
  const guest = Ritmo.create(serviceOptions(restrictedApi('guest'), createPlayer()));
  const session = await host.createSession('Sala con cierre simultáneo');
  await host.inviteUser('guest');
  await guest.joinInvitedSession(session.sessionId);
  await host.poll();

  await Promise.all([host.close(), guest.close()]);

  assert.deepEqual(server.playlists, []);
});

test('Ritmo serializes playlist deletions to avoid overlapping Navidrome mutations', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('host', server);
  const deletePlaylist = api.deletePlaylist;
  let activeDeletes = 0;
  let maxActiveDeletes = 0;
  api.deletePlaylist = (id) => {
    activeDeletes += 1;
    maxActiveDeletes = Math.max(maxActiveDeletes, activeDeletes);
    return new Promise((resolve, reject) => {
      setTimeout(() => {
        activeDeletes -= 1;
        deletePlaylist(id).then(resolve, reject);
      }, 1);
    });
  };
  const host = Ritmo.create(serviceOptions(api, createPlayer()));
  await host.createSession('Sala con borrado secuencial');

  await host.close();

  assert.equal(maxActiveDeletes, 1);
  assert.deepEqual(server.playlists, []);
});

test('Ritmo does not report cleanup success until Navidrome stops listing every playlist', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('host', server);
  api.deletePlaylist = () => Promise.resolve();
  const host = Ritmo.create(serviceOptions(api, createPlayer()));
  await host.createSession('Sala que persiste');
  const root = server.playlists.find((playlist) =>
    /^__sonaris_ritmo_v1_[a-f0-9]{8}__$/.test(playlist.name));

  await assert.rejects(host.close(), new RegExp(root.name + '.*id ' + root.id +
    '.*sigue existiendo'));
  assert.ok(server.playlists.includes(root));
});

test('Ritmo sends direct friend invitations without exposing a room code', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala de amigos');
  await host.inviteUser('guest');

  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  const invitations = await guest.refreshInvites();
  assert.deepEqual(invitations.invites, [{
    sessionId: session.sessionId,
    name: 'Sala de amigos',
    host: 'host'
  }]);

  const unauthorized = Ritmo.create(serviceOptions(createServerApi('other', server), createPlayer()));
  await assert.rejects(unauthorized.joinInvitedSession(session.sessionId), /no está dirigida/);
  await guest.joinInvitedSession(session.sessionId);
  assert.equal(guest.getSnapshot().active, true);

  await guest.close();
  await host.close();
  await unauthorized.close();
});

test('Ritmo records rejected invitations and removes them from the recipient inbox', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala con respuesta');
  await host.inviteUser('guest');

  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  const received = await guest.refreshInvites();
  assert.equal(received.invites[0].host, 'host');
  await guest.rejectInvite(session.sessionId);
  await host.poll();
  assert.deepEqual(host.getSnapshot().rejected, ['guest']);
  assert.deepEqual((await guest.refreshInvites()).invites, []);
  await host.inviteUser('guest');
  assert.deepEqual(host.getSnapshot().rejected, []);
  assert.equal((await guest.refreshInvites()).invites.length, 1);
  await guest.joinInvitedSession(session.sessionId);

  await guest.close();
  await host.close();
});

test('Ritmo cleanup preserves personal playlists and playlists from other rooms', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala para cerrar');
  const otherHost = Ritmo.create(serviceOptions(createServerApi('other-host', server), createPlayer()));
  const otherSession = await otherHost.createSession('Otra sala');
  const personalOutbox = {
    id: 'guest-personal',
    name: Ritmo.outboxPlaylistName(session.sessionId, 'guest'),
    owner: 'guest',
    comment: 'playlist personal',
    public: false,
    entry: [{ id: 'personal-track', title: 'Personal track' }]
  };
  server.playlists.push({
    id: 'personal-manual',
    name: Ritmo.outboxPlaylistName(session.sessionId, 'manual-user'),
    owner: 'manual-user',
    comment: 'playlist personal',
    public: true,
    entry: []
  }, personalOutbox);
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await assert.rejects(guest.joinSession(session.sessionId), /no pertenece|no es de Ritmo/);
  assert.equal(personalOutbox.entry[0].id, 'personal-track');

  await host.close();
  assert.ok(server.playlists.some((playlist) => playlist.id === 'personal-manual'));
  assert.ok(server.playlists.some((playlist) => playlist.id === 'guest-personal'));
  assert.ok(server.playlists.some((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(otherSession.sessionId)));
  assert.ok(!server.playlists.some((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(session.sessionId) ||
    playlist.name === Ritmo.outboxPlaylistName(session.sessionId, 'host')));
  await guest.close();
  await otherHost.close();
});

test('closing a Ritmo room preserves Social profiles and relationship data', async () => {
  const server = { playlists: [], nextId: 0 };
  const hostApi = createServerApi('host', server);
  const guestApi = createServerApi('guest', server);
  const socialOptions = (api) => ({
    api,
    player: {
      getCurrentTrack() { return null; },
      getPlaybackState() { return { isPlaying: false }; }
    },
    setInterval() { return {}; },
    clearInterval() {}
  });
  const hostSocial = Social.create(socialOptions(hostApi));
  const guestSocial = Social.create(socialOptions(guestApi));
  await hostSocial.initialize();
  await hostSocial.createProfile('Host');
  await guestSocial.initialize();
  await guestSocial.createProfile('Guest');
  await Promise.all([hostSocial.refresh(), guestSocial.refresh()]);
  await hostSocial.requestFriend('guest');

  const socialProfiles = server.playlists.filter((playlist) =>
    playlist.name === Social.profilePlaylistName(playlist.owner));
  const hostProfileId = socialProfiles.find((playlist) => playlist.owner === 'host').id;
  const guestProfileId = socialProfiles.find((playlist) => playlist.owner === 'guest').id;
  assert.deepEqual(Social.parseProfile(
    socialProfiles.find((playlist) => playlist.owner === 'host').comment
  ).requests, ['guest']);

  const host = Ritmo.create(serviceOptions(hostApi, createPlayer()));
  const session = await host.createSession('Sala temporal');
  const roomPlaylist = server.playlists.find((playlist) =>
    playlist.name === Ritmo.sessionPlaylistName(session.sessionId));
  const roomState = Ritmo.parseState(roomPlaylist.comment);
  roomState.playlistIds.push(hostProfileId);
  roomPlaylist.comment = Ritmo.serializeState(roomState);
  await host.close();

  assert.deepEqual(server.playlists.map((playlist) => playlist.id).sort(),
    [hostProfileId, guestProfileId].sort());
  assert.deepEqual(Social.parseProfile(
    server.playlists.find((playlist) => playlist.id === hostProfileId).comment
  ).requests, ['guest']);
});

test('Ritmo removes expired session playlists for other users without touching untagged playlists', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('host', server);
  const state = Ritmo.makeInitialState('a3f01c7d', 'host', 'Sala caducada');
  state.ended = true;
  state.positionAt = Date.now() - 6 * 60 * 1000;
  const sessionName = Ritmo.sessionPlaylistName(state.roomId);
  const outboxName = Ritmo.outboxPlaylistName(state.roomId, 'host');
  server.playlists.push(
    { id: 'stale-room', name: sessionName, owner: 'host', comment: JSON.stringify(state), public: true, entry: [] },
    {
      id: 'stale-outbox',
      name: outboxName,
      owner: 'host',
      comment: JSON.stringify({
        protocol: 'sonaris-ritmo',
        version: 1,
        roomId: state.roomId,
        user: 'host',
        ts: Date.now() - 6 * 60 * 1000
      }),
      public: true,
      entry: []
    },
    { id: 'untagged', name: '__sonaris_ritmo_v1_deadbeef_from_host__', owner: 'host', comment: 'manual', public: true, entry: [] }
  );
  const ritmo = Ritmo.create(serviceOptions(api, createPlayer()));
  await ritmo.refreshInvites();
  assert.deepEqual(server.playlists.map((playlist) => playlist.id), ['untagged']);
  await ritmo.close();
});

test('Ritmo removes an owned outbox as soon as its room playlist is gone', async () => {
  const server = { playlists: [], nextId: 0 };
  const orphanedOutbox = {
    id: 'orphaned-outbox',
    name: Ritmo.outboxPlaylistName('a3f01c7d', 'guest'),
    owner: 'guest',
    comment: JSON.stringify({
      protocol: 'sonaris-ritmo',
      version: 1,
      roomId: 'a3f01c7d',
      user: 'guest',
      ts: Date.now()
    }),
    public: true,
    entry: [{ id: 'temporary-suggestion' }]
  };
  const personalPlaylist = {
    id: 'personal',
    name: 'My playlist',
    owner: 'guest',
    comment: '',
    public: false,
    entry: []
  };
  server.playlists.push(orphanedOutbox, personalPlaylist);

  const ritmo = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await ritmo.refreshInvites();

  assert.deepEqual(server.playlists.map((playlist) => playlist.id), ['personal']);
  await ritmo.close();
});

test('Ritmo refuses the host account and a second device using an active guest account', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('same-user', server), createPlayer()));
  const session = await host.createSession('Sala');
  const sameAccount = Ritmo.create(serviceOptions(createServerApi('same-user', server), createPlayer()));
  await assert.rejects(sameAccount.joinSession(session.sessionId), /cuenta Navidrome distinta/);

  const firstDevice = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await firstDevice.joinSession(session.sessionId);
  const secondDevice = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await assert.rejects(secondDevice.joinSession(session.sessionId), /otro dispositivo/);

  await firstDevice.close();
  await host.close();
});

test('Ritmo reports playlist cleanup failures when closing a room', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('host', server);
  api.deletePlaylist = () => Promise.reject(new Error('Navidrome no disponible'));
  const host = Ritmo.create(serviceOptions(api, createPlayer()));
  await host.createSession('Sala');
  await assert.rejects(host.close(), /Playlist .*\(id playlist-\d+\): Navidrome no disponible/);
  assert.match(host.getSnapshot().error, /Navidrome no disponible/);
});

test('the host can expel a guest without closing the room', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala');
  const guestPlayer = createPlayer();
  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), guestPlayer));
  await guest.joinSession(session.sessionId);
  await host.poll();
  assert.equal(host.getSnapshot().participants.length, 1);

  await host.kickUser('guest');
  await host.poll();
  assert.equal(host.getSnapshot().active, true);
  assert.equal(host.getSnapshot().participants.length, 0);
  await guest.poll();
  assert.equal(guest.getSnapshot().active, false);
  assert.equal(guestPlayer.locked, false);
  await assert.rejects(guest.joinSession(session.sessionId), /bloqueado/);
  await host.close();
});
