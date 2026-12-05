const test = require('node:test');
const assert = require('node:assert/strict');
const Social = require('../js/social.js');

function createServerApi(username, server) {
  return {
    username,
    serverUrl: 'https://music.example.test',
    createPlaylist(name, _songIds, comment) {
      const playlist = {
        id: 'playlist-' + (++server.nextId),
        name,
        owner: username,
        comment: comment || '',
        public: false
      };
      server.playlists.push(playlist);
      return Promise.resolve({ playlist });
    },
    getPlaylists() {
      return Promise.resolve(server.playlists.filter((playlist) =>
        playlist.owner === username || playlist.public));
    },
    getPlaylist(id) {
      const playlist = server.playlists.find((candidate) => candidate.id === id);
      if (!playlist) return Promise.reject(new Error('Playlist missing'));
      return Promise.resolve({ ...playlist });
    },
    updatePlaylist(id, changes) {
      const playlist = server.playlists.find((candidate) => candidate.id === id);
      if (!playlist) return Promise.reject(new Error('Playlist missing'));
      if (changes.comment !== undefined) playlist.comment = changes.comment;
      if (changes.isPublic !== undefined) playlist.public = changes.isPublic;
      return Promise.resolve();
    },
    deletePlaylist(id) {
      const index = server.playlists.findIndex((playlist) => playlist.id === id);
      if (index >= 0) server.playlists.splice(index, 1);
      return Promise.resolve();
    }
  };
}

function createSocial(username, server, player) {
  return Social.create({
    api: createServerApi(username, server),
    player: player || {
      getCurrentTrack() { return null; },
      getPlaybackState() { return { isPlaying: false }; }
    },
    setInterval() { return {}; },
    clearInterval() {}
  });
}

test('social profiles are public server playlists with unique nicknames', async () => {
  const server = { playlists: [], nextId: 0 };
  const alice = createSocial('alice', server);
  const bob = createSocial('bob', server);

  assert.equal((await alice.initialize()).hasProfile, false);
  await alice.createProfile('Luna');
  await bob.initialize();
  await assert.rejects(bob.createProfile('luna'), /ya está en uso/);
  await bob.createProfile('Sol');

  assert.equal(server.playlists.length, 2);
  assert.ok(server.playlists.every((playlist) => playlist.public));
  assert.equal(Social.parseProfile(server.playlists[0].comment).nickname, 'Luna');
});

test('friends can find profiles by nickname, request, accept, and remove friendship', async () => {
  const server = { playlists: [], nextId: 0 };
  const alice = createSocial('alice', server);
  const bob = createSocial('bob', server);
  await alice.initialize();
  await alice.createProfile('Luna');
  await bob.initialize();
  await bob.createProfile('Sol');
  await Promise.all([alice.refresh(), bob.refresh()]);

  await alice.requestFriend('bob');
  await bob.refresh();
  assert.equal(bob.getSnapshot().users.find((user) => user.username === 'alice').incomingRequest, true);

  await bob.acceptRequest('alice');
  await alice.refresh();
  assert.equal(alice.getSnapshot().users.find((user) => user.username === 'bob').isFriend, true);
  assert.equal(bob.getSnapshot().users.find((user) => user.username === 'alice').isFriend, true);

  await alice.removeFriend('bob');
  await bob.refresh();
  assert.equal(alice.getSnapshot().users.find((user) => user.username === 'bob').isFriend, false);
  assert.equal(bob.getSnapshot().users.find((user) => user.username === 'alice').isFriend, false);

  // Volver a ser amigos pide una solicitud nueva.
  await alice.refresh();
  await alice.requestFriend('bob');
  await bob.refresh();
  assert.equal(bob.getSnapshot().users.find((user) => user.username === 'alice').incomingRequest, true);
  await bob.acceptRequest('alice');
  await alice.refresh();
  assert.equal(alice.getSnapshot().users.find((user) => user.username === 'bob').isFriend, true);
  assert.equal(bob.getSnapshot().users.find((user) => user.username === 'alice').isFriend, true);
});

test('listening status is shared automatically while the user is online', async () => {
  const server = { playlists: [], nextId: 0 };
  const player = {
    getCurrentTrack() { return { title: 'Canción', artist: 'Artista', album: 'Disco', coverArt: 'cover-1', duration: 180 }; },
    getPlaybackState() { return { isPlaying: true, positionSeconds: 42, durationSeconds: 180 }; }
  };
  const alice = createSocial('alice', server, player);
  const bob = createSocial('bob', server);
  await alice.initialize();
  await alice.createProfile('Luna');
  await bob.initialize();
  await bob.createProfile('Sol');
  await Promise.all([alice.refresh(), bob.refresh()]);
  await alice.requestFriend('bob');
  await bob.refresh();
  await bob.acceptRequest('alice');
  await alice.refresh();
  await bob.refresh();

  await alice.publishPresence();
  await bob.refresh();
  assert.deepEqual(bob.getSnapshot().users.find((user) => user.username === 'alice').listening, {
    id: '',
    title: 'Canción',
    artist: 'Artista',
    album: 'Disco',
    playing: true,
    coverArt: 'cover-1',
    positionSeconds: 42,
    durationSeconds: 180
  });
});

test('existing profiles that opted out are upgraded to automatic sharing', async () => {
  const server = { playlists: [], nextId: 0 };
  const player = {
    getCurrentTrack() { return { title: 'Canción', artist: 'Artista', album: 'Disco' }; },
    getPlaybackState() { return { isPlaying: true }; }
  };
  const original = createSocial('alice', server, player);
  await original.initialize();
  await original.createProfile('Luna');
  await original.publishPresence();

  const legacyProfile = Social.parseProfile(server.playlists[0].comment);
  legacyProfile.shareListening = false;
  legacyProfile.listening = null;
  legacyProfile.lastSeen = Date.now();
  server.playlists[0].comment = Social.serializeProfile(legacyProfile);

  const upgraded = createSocial('alice', server, player);
  await upgraded.initialize();
  await upgraded.publishPresence();
  assert.equal(Social.parseProfile(server.playlists[0].comment).shareListening, true);
  assert.equal(Social.parseProfile(server.playlists[0].comment).listening.title, 'Canción');
});

test('users can change their nickname without replacing their profile', async () => {
  const server = { playlists: [], nextId: 0 };
  const alice = createSocial('alice', server);
  const bob = createSocial('bob', server);
  await alice.initialize();
  await alice.createProfile('Luna');
  await bob.initialize();
  await bob.createProfile('Sol');
  await Promise.all([alice.refresh(), bob.refresh()]);

  await alice.updateNickname('Aurora');
  assert.equal(alice.getSnapshot().profile.nickname, 'Aurora');
  assert.equal(Social.parseProfile(server.playlists[0].comment).nickname, 'Aurora');
  await assert.rejects(alice.updateNickname('Sol'), /ya está en uso/);
});

test('social metadata playlists are hidden from the normal library', () => {
  assert.equal(Social.isInternalPlaylist(Social.profilePlaylistName('alice')), true);
  assert.equal(Social.isInternalPlaylist('__sonaris_ritmo_v1_a3f01c7d__'), true);
  assert.equal(Social.isInternalPlaylist('My playlist'), false);
});

test('a failed public-profile setup removes its private placeholder playlist', async () => {
  const server = { playlists: [], nextId: 0 };
  const api = createServerApi('alice', server);
  api.updatePlaylist = () => Promise.reject(new Error('No se pudo hacer pública'));
  const social = Social.create({
    api,
    setInterval() { return {}; },
    clearInterval() {}
  });
  await social.initialize();

  await assert.rejects(social.createProfile('Luna'), /No se pudo hacer pública/);
  assert.equal(server.playlists.length, 0);
});

async function pair() {
  const server = { playlists: [], nextId: 0 };
  const alice = createSocial('alice', server);
  const bob = createSocial('bob', server);
  await alice.initialize();
  await alice.createProfile('Luna');
  await bob.initialize();
  await bob.createProfile('Sol');
  await Promise.all([alice.refresh(), bob.refresh()]);
  return { server, alice, bob };
}
const seen = (social, name) => social.getSnapshot().users.find((user) => user.username === name);

test('a request can be rejected and later accepted by adding the person back', async () => {
  const { alice, bob } = await pair();
  await alice.requestFriend('bob');
  await bob.refresh();
  await bob.rejectRequest('alice');
  await alice.refresh();
  assert.equal(seen(bob, 'alice').incomingRequest, false);
  assert.equal(seen(alice, 'bob').declined, true);
  assert.equal(seen(alice, 'bob').isFriend, false);

  await bob.requestFriend('alice');
  await alice.refresh();
  assert.equal(seen(alice, 'bob').isFriend, true);
  assert.equal(seen(bob, 'alice').isFriend, true);
});

test('a refresh running at the same time does not undo a change', async () => {
  const { server, alice } = await pair();
  await Promise.all([alice.refresh(), alice.requestFriend('bob'), alice.refresh()]);
  await alice.publishPresence();
  assert.deepEqual(Social.parseProfile(server.playlists[0].comment).requests, ['bob']);
});

async function friends() {
  const world = await pair();
  await world.alice.requestFriend('bob');
  await world.bob.refresh();
  await world.bob.acceptRequest('alice');
  await world.alice.refresh();
  return world;
}

for (const [remover, other] of [['alice', 'bob'], ['bob', 'alice']]) {
  test(`after ${remover} removes ${other}, the removed one can ask again`, async () => {
    const world = await friends();
    await world[remover].removeFriend(other);
    await world[other].refresh();
    // El eliminado sigue viendo al otro, sin amistad ni solicitudes antiguas.
    const view = seen(world[other], remover);
    assert.deepEqual([view.isFriend, view.requested, view.incomingRequest], [false, false, false]);
    await world[other].requestFriend(remover);
    await world[remover].refresh();
    assert.equal(seen(world[remover], other).incomingRequest, true);
    await world[remover].acceptRequest(other);
    await world[other].refresh();
    assert.equal(seen(world[other], remover).isFriend, true);
    assert.equal(seen(world[remover], other).isFriend, true);
  });
}

test('presence does not depend on both computers having the same time', async () => {
  const { server, alice } = await friends();
  const playlist = server.playlists.find((item) => item.owner === 'bob');
  const beat = (value) => {
    const profile = JSON.parse(playlist.comment);
    profile.lastSeen = value;
    playlist.comment = JSON.stringify(profile);
  };
  const late = Date.now() - 600000;
  const fresh = createSocial('alice', server);
  beat(late);
  await fresh.initialize();
  assert.equal(seen(fresh, 'bob').online, false);
  beat(late + 10000);
  await fresh.refresh();
  assert.equal(seen(fresh, 'bob').online, true);
  beat(0);
  await fresh.refresh();
  assert.equal(seen(fresh, 'bob').online, false);
});
