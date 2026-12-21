'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { PyFixSession, buildArgs } = require('../lib/protocol');

function fakeChild(lines) {
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.stderr = new PassThrough();
  child.stdin = { written: [], write(s) { this.written.push(JSON.parse(s)); } };
  child.killed = false;
  child.kill = () => { child.killed = true; setImmediate(() => child.emit('close', null)); };
  setImmediate(() => {
    for (const l of lines) child.stdout.write(JSON.stringify(l) + '\n');
    setImmediate(() => child.emit('close', 0));
  });
  return child;
}

test('buildArgs uses an argv list with the selected interpreter and no shell string', () => {
  assert.deepStrictEqual(buildArgs('a.py', '/py'), ['-m', 'pyfix', 'ide', 'a.py', '--python', '/py', '--no-execute']);
  assert.ok(buildArgs('a.py', '/py', { noExecute: false, timeout: 5 }).includes('--timeout'));
  assert.ok(!buildArgs('a.py', '/py', { noExecute: false }).includes('--no-execute'));
});

test('approval is sent only for an exact true', async () => {
  const child = fakeChild([
    { type: 'request', id: 1, request: 'approve_repair', proposal: {} },
    { type: 'request', id: 2, request: 'approve_repair', proposal: {} },
    { type: 'request', id: 3, request: 'approve_repair', proposal: {} },
    { type: 'event', event: 'done', success: true },
  ]);
  const answers = [true, 'yes', undefined];
  const s = new PyFixSession({ python: 'py', file: 'a.py', spawnFn: () => child });
  const final = await s.run({ onRequest: async () => answers.shift() });
  assert.deepStrictEqual(child.stdin.written.map((w) => w.approve), [true, false, false]);
  assert.strictEqual(final.event, 'done');
});

test('a throwing or rejecting UI means refusal', async () => {
  const child = fakeChild([{ type: 'request', id: 1, request: 'approve_execution' }, { type: 'event', event: 'done' }]);
  const s = new PyFixSession({ python: 'py', file: 'a.py', spawnFn: () => child });
  await s.run({ onRequest: async () => { throw new Error('dialog failed'); } });
  assert.strictEqual(child.stdin.written[0].approve, false);
});

test('cancel kills the process', async () => {
  const child = new EventEmitter();
  child.stdout = new PassThrough(); child.stderr = new PassThrough();
  child.stdin = { write() {} }; child.killed = false;
  child.kill = () => { child.killed = true; setImmediate(() => child.emit('close', null)); };
  const s = new PyFixSession({ python: 'py', file: 'a.py', spawnFn: () => child });
  const p = s.run({ onRequest: async () => true });
  s.cancel();
  const final = await p;
  assert.ok(child.killed);
  assert.strictEqual(final.event, 'error');
});

test('spawn failure resolves to an error result', async () => {
  const s = new PyFixSession({ python: 'py', file: 'a.py', spawnFn: () => { throw new Error('ENOENT'); } });
  assert.strictEqual((await s.run({})).event, 'error');
});

// Genuine integration of the protocol against the real Python engine (NOT a VS Code test).
const python = process.env.PYFIX_PYTHON || 'python3';
const havePyfix = spawnSync(python, ['-c', 'import pyfix']).status === 0;

test('real engine: full repair flow over the protocol', { skip: !havePyfix && 'pyfix not importable' }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyfixvs-'));
  const file = path.join(dir, 't.py');
  fs.writeFileSync(file, 'for i in range(0,4\nprint(i)\ni*=2\n');
  const s = new PyFixSession({ python, file, cwd: dir });
  let repairs = 0;
  const final = await s.run({ onRequest: async (m) => { if (m.request === 'approve_repair') repairs++; return m.request === 'approve_repair'; } });
  assert.strictEqual(repairs, 3);
  assert.strictEqual(final.ready_for_execution, true);
  assert.strictEqual(fs.readFileSync(file, 'utf8'), 'for i in range(0,4):\n    print(i)\ni*=2\n');
});

test('real engine: rejecting leaves the file untouched', { skip: !havePyfix && 'pyfix not importable' }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyfixvs-'));
  const file = path.join(dir, 't.py');
  const src = 'if x == 1\n    pass\n';
  fs.writeFileSync(file, src);
  await new PyFixSession({ python, file, cwd: dir }).run({ onRequest: async () => false });
  assert.strictEqual(fs.readFileSync(file, 'utf8'), src);
});
