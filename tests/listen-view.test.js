const test = require('node:test');
const assert = require('node:assert/strict');
const ListenView = require('../js/listen-view.js');

test('daily activity includes days without listens and stops at the period bounds', () => {
  const days = ListenView.recentDays({
    from: '2026-03-01T00:00:00Z',
    to: '2026-04-01T00:00:00Z',
    daily: [{ date: '2026-03-02', listen_count: 4 }]
  }, new Date('2026-03-05T12:00:00Z'));
  assert.deepEqual(days.map((day) => [day.date, day.listen_count]), [
    ['2026-03-01', 0], ['2026-03-02', 4], ['2026-03-03', 0], ['2026-03-04', 0], ['2026-03-05', 0]
  ]);
});

test('daily activity of a past period ends on its last day', () => {
  const days = ListenView.recentDays({
    from: '2026-02-01T00:00:00Z', to: '2026-03-01T00:00:00Z', daily: []
  }, new Date('2026-03-05T12:00:00Z'));
  assert.equal(days.length, 14);
  assert.equal(days[13].date, '2026-02-28');
});
