const test = require('node:test');
const assert = require('node:assert/strict');
const Admin = require('../js/wrapped-admin.js');

test('only the latest wrapped can be closed, followed or undone', () => {
  const editions = [
    { year: 2026, from: '2026-01-01T00:00:00Z', to: '2026-12-20T00:00:00Z', unlocked: true },
    { year: 2027, from: '2026-12-20T00:00:00Z', to: null, unlocked: false }
  ];
  assert.deepEqual(Admin.actions(editions, editions[0]).map((a) => a.payload), [{ year: 2026, unlocked: false }]);
  assert.deepEqual(Admin.actions(editions, editions[1]).map((a) => a.payload), [
    { year: 2027, unlocked: true }, { action: 'close', year: 2027 },
    { action: 'create', year: 2028 }, { action: 'delete', year: 2027 }
  ]);
});
