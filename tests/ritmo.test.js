const test = require('node:test');
const assert = require('node:assert/strict');
const Ritmo = require('../js/ritmo.js');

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
      return Promise.resolve({
        id: playlist.id,
        name: playlist.name,
        comment: playlist.comment,
        entry: playlist.entry.slice()
      });
    },
    updatePlaylist(id, changes) {
      const playlist = playlists.find((candidate) => candidate.id === id);
      if (!playlist) return Promise.reject(new Error('Playlist missing'));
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
    setSynchronizedPlayback(track, _api, position, playing) {
      this.current = track;
      this.positionSeconds = position;
      this.playing = playing;
    },
    stop() { this.current = null; this.queue = []; this.playing = false; }
  };
}

function serviceOptions(api, player) {
  return {
    api,
    player,
    setInterval() { return {}; },
    clearInterval() {}
  };
}

test('Ritmo uses its own playlist namespace and versioned state format', () => {
  const initial = Ritmo.makeInitialState('a3f01c7d', 'host', 'Sala');
  assert.equal(initial.protocol, 'sonaris-ritmo');
  assert.equal(initial.version, 1);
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
  outbox.comment = JSON.stringify({ ts: Date.now() - 60000 });

  await host.poll();
  const suggestion = host.getSnapshot().suggestions[0];
  assert.equal(suggestion.trackId, 'track-direct');
  assert.equal(suggestion.addedBy, 'guest');
});

test('closing the host room removes all Ritmo playlists including active guest outboxes', async () => {
  const server = { playlists: [], nextId: 0 };
  const host = Ritmo.create(serviceOptions(createServerApi('host', server), createPlayer()));
  const session = await host.createSession('Sala que se cerrará');
  await host.inviteUser('guest');

  const guest = Ritmo.create(serviceOptions(createServerApi('guest', server), createPlayer()));
  await guest.joinInvitedSession(session.sessionId);

  assert.equal(server.playlists.filter((playlist) =>
    playlist.name.indexOf('__sonaris_ritmo_v1_') === 0).length >= 3, true);
  await host.close();
  assert.deepEqual(server.playlists.filter((playlist) =>
    playlist.name.indexOf('__sonaris_ritmo_v1_') === 0), []);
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
  await assert.rejects(host.close(), /limpieza de Ritmo.*Navidrome no disponible/);
  assert.match(host.getSnapshot().error, /Navidrome no disponible/);
});
