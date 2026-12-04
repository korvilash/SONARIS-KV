const test = require('node:test');
const assert = require('node:assert/strict');
const TabsReveal = require('../js/tabs-reveal.js');

test('the section bar hides going down and returns after a small scroll up', () => {
  const next = TabsReveal.createState();
  assert.equal(next(100, false), false);
  assert.equal(next(900, true), true);
  assert.equal(next(894, true), true);
  assert.equal(next(886, true), false);
  assert.equal(next(950, true), true);
  assert.equal(next(0, false), false);
});
