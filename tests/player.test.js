const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function createPlayer() {
  const elements = {};
  const streamRequests = [];
  const scrobbles = [];
  let nativeState = 'NONE';
  let listener = null;
  const native = {
    setListener(value) { listener = value; },
    getState() { return nativeState; },
    open(url) { streamRequests.push(url); nativeState = 'IDLE'; },
    prepareAsync(success) { nativeState = 'READY'; success(); },
    play() { nativeState = 'PLAYING'; },
    pause() { nativeState = 'PAUSED'; },
    stop() { nativeState = 'IDLE'; },
    close() { nativeState = 'NONE'; },
    getDuration() { return 300000; },
    seekTo() {}
  };
  const document = {
    createElement() {
      return {
        addEventListener() {},
        play() { return Promise.resolve(); },
        pause() {},
        removeAttribute() {},
        load() {},
        paused: true
      };
    },
    getElementById(id) {
      if (!elements[id]) {
        elements[id] = {
          addEventListener() {},
          setAttribute() {},
          hidden: true,
          textContent: '',
          value: '0'
        };
      }
      return elements[id];
    }
  };
  const context = {
    document,
    webapis: { avplay: native },
    SubsonicApi: {
      shouldScrobble(position, duration) {
        return duration > 0 && position >= Math.min(duration / 2, 240);
      }
    },
    Date: { now: () => 1700000000000 },
    Promise
  };
  vm.runInNewContext(fs.readFileSync(require.resolve('../js/player.js'), 'utf8'), context);
  const api = {
    streamUrl(id, options) {
      streamRequests.push({ id, options });
      return 'https://music.example.test/rest/stream.view?id=' + id;
    },
    scrobble(id, time) {
      scrobbles.push({ id, time });
      return Promise.resolve();
    }
  };
  return {
    player: context.SonarisKVPlayer,
    native,
    streamRequests,
    scrobbles,
    play() { this.player.play({ id: 'song-1', title: 'Test song', duration: 300 }, api); },
    listener() { return listener; }
  };
}

test('AVPlay playback submits exactly one scrobble when the threshold is reached', () => {
  const fixture = createPlayer();
  fixture.play();
  fixture.listener().oncurrentplaytime(149000);
  assert.equal(fixture.scrobbles.length, 0);
  fixture.listener().oncurrentplaytime(150000);
  assert.equal(fixture.scrobbles.length, 1);
  assert.equal(fixture.scrobbles[0].id, 'song-1');
  assert.equal(fixture.scrobbles[0].time, 1700000000000);
  fixture.listener().oncurrentplaytime(200000);
  assert.equal(fixture.scrobbles.length, 1);
});

test('unsupported AVPlay format retries with an explicit MP3 server transcode', () => {
  const fixture = createPlayer();
  fixture.play();
  fixture.listener().onerrormsg('PLAYER_ERROR_NOT_SUPPORTED_FORMAT', 'format unsupported');
  const transcode = fixture.streamRequests.find((request) =>
    typeof request === 'object' && request.options && request.options.format === 'mp3'
  );
  assert.ok(transcode);
  assert.equal(transcode.options.maxBitRate, 320);
});

test('stopping playback closes AVPlay and ignores late time callbacks', () => {
  const fixture = createPlayer();
  fixture.play();
  const oldListener = fixture.listener();
  fixture.player.stop();
  assert.equal(fixture.native.getState(), 'NONE');
  oldListener.oncurrentplaytime(200000);
  assert.equal(fixture.scrobbles.length, 0);
});
