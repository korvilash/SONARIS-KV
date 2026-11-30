const test = require('node:test');
const assert = require('node:assert/strict');
const SubsonicApi = require('../js/subsonic-api.js');

function fakeApi(response) {
  const calls = [];
  const api = new SubsonicApi({
    serverUrl: 'https://music.example.test/base/',
    username: 'listener',
    password: 'secret',
    makeSalt: () => 'fixed-salt',
    fetch: async (url) => {
      calls.push(url);
      return { ok: true, json: async () => response };
    }
  });
  return { api, calls };
}

test('Subsonic authentication token uses md5(password + salt)', () => {
  assert.equal(SubsonicApi.md5('abc'), '900150983cd24fb0d6963f7d28e17f72');
  assert.equal(SubsonicApi.md5('secretfixed-salt'), '9fe6f34cac87f84c765c85e8263b63bb');
});

test('scrobble submits an audibly played track and checks the server response', async () => {
  const { api, calls } = fakeApi({ 'subsonic-response': { status: 'ok', version: '1.16.1' } });
  await api.scrobble('track-7', 1700000000000);
  const url = new URL(calls[0]);
  assert.equal(url.pathname, '/base/rest/scrobble.view');
  assert.equal(url.searchParams.get('id'), 'track-7');
  assert.equal(url.searchParams.get('submission'), 'true');
  assert.equal(url.searchParams.get('time'), '1700000000000');
});

test('scrobble reports Navidrome API errors instead of treating them as success', async () => {
  const { api } = fakeApi({
    'subsonic-response': {
      status: 'failed',
      error: { code: 10, message: 'Invalid credentials' }
    }
  });
  await assert.rejects(api.scrobble('track-7'), /Invalid credentials/);
});

test('favorites use Subsonic star and unstar endpoints', async () => {
  const { api, calls } = fakeApi({ 'subsonic-response': { status: 'ok' } });
  await api.setStarred('track-7', true);
  await api.setStarred('track-7', false);
  assert.equal(new URL(calls[0]).pathname, '/base/rest/star.view');
  assert.equal(new URL(calls[1]).pathname, '/base/rest/unstar.view');
  assert.equal(new URL(calls[0]).searchParams.get('id'), 'track-7');
  assert.equal(new URL(calls[1]).searchParams.get('id'), 'track-7');
});

test('getStarred returns the server favorite collections', async () => {
  const starred = { song: [{ id: 'track-7' }], album: [], artist: [] };
  const { api, calls } = fakeApi({
    'subsonic-response': { status: 'ok', starred }
  });
  assert.equal(await api.getStarred(), starred);
  assert.equal(new URL(calls[0]).pathname, '/base/rest/getStarred.view');
});

test('stream URL supports an explicit server-side compatibility transcode', () => {
  const { api } = fakeApi({ 'subsonic-response': { status: 'ok' } });
  const url = new URL(api.streamUrl('track-8', { format: 'mp3', maxBitRate: 320 }));
  assert.equal(url.pathname, '/base/rest/stream.view');
  assert.equal(url.searchParams.get('id'), 'track-8');
  assert.equal(url.searchParams.get('format'), 'mp3');
  assert.equal(url.searchParams.get('maxBitRate'), '320');
});

test('scrobble threshold is the earlier of half the track or four minutes', () => {
  assert.equal(SubsonicApi.shouldScrobble(149, 300), false);
  assert.equal(SubsonicApi.shouldScrobble(150, 300), true);
  assert.equal(SubsonicApi.shouldScrobble(239, 900), false);
  assert.equal(SubsonicApi.shouldScrobble(240, 900), true);
  assert.equal(SubsonicApi.shouldScrobble(20, 0), false);
});
