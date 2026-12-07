const test = require('node:test');
const assert = require('node:assert');
const SectionMemory = require('../js/section-memory.js');

test('recuerda ruta, camino de vuelta y altura de cada sección', () => {
  const memory = SectionMemory.create();
  const history = [{ type: 'section', section: 'playlists' }];
  memory.save('playlists', { type: 'playlist', id: '7' }, history, 420);
  history.push({ type: 'search', query: 'otra' });

  assert.deepStrictEqual(memory.take('playlists'), {
    route: { type: 'playlist', id: '7' },
    history: [{ type: 'section', section: 'playlists' }],
    scrollY: 420
  });
  assert.strictEqual(memory.take('playlists'), null);
});

test('clear olvida todas las secciones', () => {
  const memory = SectionMemory.create();
  memory.save('albums', { type: 'section', section: 'albums' }, [], 10);
  memory.clear();
  assert.strictEqual(memory.take('albums'), null);
});
