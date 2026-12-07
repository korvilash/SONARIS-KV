const test = require('node:test');
const assert = require('node:assert/strict');
const SonarisSearchView = require('../js/search-view.js');

function node() {
  const element = {
    children: [], handlers: {},
    appendChild(child) { this.children.push(child); },
    addEventListener(type, handler) { this.handlers[type] = handler; },
    setAttribute() {},
    focus() {},
    querySelectorAll() { return []; }
  };
  let content = '';
  Object.defineProperty(element, 'textContent', {
    get() { return content; },
    set(value) { content = value; element.children = []; }
  });
  return element;
}

test('recent searches keep what was opened, newest first, per user', () => {
  const stored = new Map();
  globalThis.localStorage = {
    getItem: (key) => stored.get(key) || null,
    setItem: (key, value) => stored.set(key, value),
    removeItem: (key) => stored.delete(key)
  };
  globalThis.document = { createElement: node };
  const items = node();
  const opened = [];
  let username = 'ana';
  const view = SonarisSearchView.create({
    items,
    getApi: () => ({ serverUrl: 'http://music.local/', username }),
    setCover() {},
    setMessage() {},
    openArtist: (artist) => opened.push(artist.name),
    openAlbum: (album) => opened.push(album.name),
    playSong: (song) => opened.push(song.title)
  });
  const names = () => {
    view.render();
    if (!items.children.length) return [];
    return items.children[0].children[1].children.map((card) => card.children[0].title);
  };

  view.add('artist', { id: '1', name: 'Artista' });
  view.add('album', { id: '2', name: 'Disco' });
  view.add('song', { id: '3', title: 'Suelta' });
  view.add('artist', { id: '1', name: 'Artista' });
  assert.deepEqual(names(), ['Artista', 'Suelta', 'Disco']);

  items.children[0].children[1].children[1].children[0].handlers.click();
  assert.deepEqual(opened, ['Suelta']);

  // El botón × quita solo esa entrada.
  view.render();
  items.children[0].children[1].children[0].children[1].handlers.click();
  assert.deepEqual(names(), ['Artista', 'Disco']);

  username = 'luis';
  assert.deepEqual(names(), []);
  delete globalThis.document;
  delete globalThis.localStorage;
});
