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

// Doble mínimo del DOM: solo lo que usa el formulario de conexión.
function element() {
  return {
    children: [], handlers: {}, value: '', textContent: '', hidden: false,
    classList: { add() {} },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    setAttribute() {},
    addEventListener(name, handler) { this.handlers[name] = handler; }
  };
}

function find(node, match) {
  if (match(node)) return node;
  for (const child of node.children || []) {
    const found = find(child, match);
    if (found) return found;
  }
  return null;
}

test('the connect form pairs with a code and only uses a token when asked to', async () => {
  const calls = [];
  const status = { pending: 0, rejected: 0, error: '' };
  global.SonarisListen = {
    getEndpoint: () => (calls.length ? 'http://192.168.1.25:8765' : ''),
    isConfigured: () => false,
    getStatus: () => status,
    onStatus() {},
    register(...args) { calls.push(['register', ...args]); return Promise.resolve({ kind: 'pair', status }); },
    configure(...args) { calls.push(['configure', ...args]); return Promise.resolve(status); }
  };
  global.document = { createElement: element, createTextNode: element, querySelector: () => null };
  const items = element();
  items.removeChild = () => {};
  ListenView.create({
    items, title: element(), clearItems() {}, setMessage() {}, navigation: () => 1
  }).loadListen(1);

  const form = find(items, (node) => node.className === 'listen-config-form');
  const input = (placeholder) => find(form, (node) => node.placeholder === placeholder);
  const button = (label) => find(form, (node) => node.textContent === label);
  const submit = () => form.handlers.submit({ preventDefault() {} });

  input('192.168.1.25').value = '192.168.1.25';
  input('1234-5678').value = '1234-5678';
  submit();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls[0], ['register', '192.168.1.25', '1234-5678', undefined]);
  assert.ok(find(form, (node) => node.textContent === 'Dispositivo conectado hasta cerrar la aplicación.'));

  button('Usar un token').handlers.click();
  find(form, (node) => node.type === 'password').value = 'secret';
  submit();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls.pop(), ['configure', 'http://192.168.1.25:8765', 'secret', undefined]);
});
