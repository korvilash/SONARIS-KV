const test = require('node:test');
const assert = require('node:assert/strict');
const LoginStorage = require('../js/login-storage.js');

const credentials = {
  serverUrl: 'https://music.example.test/',
  username: 'listener',
  password: 'secret'
};

function installStorage(implementation) {
  const previous = global.localStorage;
  global.localStorage = implementation;
  return () => {
    if (previous === undefined) delete global.localStorage;
    else global.localStorage = previous;
  };
}

test('remembered Navidrome identity is restored without persisting its password', () => {
  const values = {};
  const restore = installStorage({
    getItem: (key) => values[key] || null,
    setItem: (key, value) => { values[key] = value; },
    removeItem: (key) => { delete values[key]; }
  });
  try {
    assert.equal(LoginStorage.save(credentials), null);
    assert.deepEqual(LoginStorage.read(), {
      credentials: {
        serverUrl: 'https://music.example.test',
        username: 'listener'
      },
      error: null
    });
    assert.equal(values['sonaris-kv.remembered-login.v2'].includes('secret'), false);
    assert.equal(LoginStorage.clear(), null);
    assert.deepEqual(LoginStorage.read(), { credentials: null, error: null });
  } finally {
    restore();
  }
});

test('legacy saved passwords are discarded while keeping the Navidrome identity', () => {
  const values = {
    'sonaris-kv.remembered-login.v1': JSON.stringify(credentials)
  };
  const restore = installStorage({
    getItem: (key) => values[key] || null,
    setItem: (key, value) => { values[key] = value; },
    removeItem: (key) => { delete values[key]; }
  });
  try {
    assert.deepEqual(LoginStorage.read(), {
      credentials: {
        serverUrl: 'https://music.example.test',
        username: 'listener'
      },
      error: null
    });
    assert.equal(values['sonaris-kv.remembered-login.v1'], undefined);
    assert.equal(values['sonaris-kv.remembered-login.v2'].includes('secret'), false);
  } finally {
    restore();
  }
});

test('invalid remembered credentials are discarded', () => {
  const values = { 'sonaris-kv.remembered-login.v1': '{"serverUrl":"file:///tmp"}' };
  const restore = installStorage({
    getItem: (key) => values[key] || null,
    setItem: (key, value) => { values[key] = value; },
    removeItem: (key) => { delete values[key]; }
  });
  try {
    assert.deepEqual(LoginStorage.read(), { credentials: null, error: null });
    assert.equal(values['sonaris-kv.remembered-login.v1'], undefined);
  } finally {
    restore();
  }
});

test('storage failures are returned to the caller', () => {
  const failure = new Error('storage disabled');
  const restore = installStorage({
    getItem: () => { throw failure; },
    setItem: () => { throw failure; },
    removeItem: () => { throw failure; }
  });
  try {
    assert.equal(LoginStorage.read().error, failure);
    assert.equal(LoginStorage.save(credentials), failure);
    assert.equal(LoginStorage.clear(), failure);
  } finally {
    restore();
  }
});
