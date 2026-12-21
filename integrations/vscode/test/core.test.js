'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const { register, selectInterpreter } = require('../lib/core');

function mockVscode({ settings = {}, pythonSettings = {}, active = 'ok', answers = [] } = {}) {
  const registered = {};
  const created = { terminals: [], messages: [] };
  const doc = { languageId: 'python', isUntitled: false, isDirty: false, fileName: '/w/t.py', uri: { fsPath: '/w/t.py' }, save: async () => true };
  const vscode = {
    ProgressLocation: { Notification: 15 },
    DiagnosticSeverity: { Warning: 1 },
    Range: class { constructor(...a) { this.a = a; } },
    Diagnostic: class { constructor(r, m, s) { Object.assign(this, { r, m, s }); } },
    window: {
      activeTextEditor: active === 'none' ? undefined : { document: doc },
      createOutputChannel: () => ({ appendLine() {}, append() {}, clear() {}, show() {}, dispose() {} }),
      showWarningMessage: (m) => { created.messages.push(m); },
      showErrorMessage: (m) => { created.messages.push(m); },
      showInformationMessage: async (m, opts, ...buttons) => { created.messages.push(m); return answers.shift(); },
      withProgress: (o, fn) => fn({}, { onCancellationRequested: () => {} }),
      createTerminal: (o) => { created.terminals.push(o); return { show() {} }; },
    },
    languages: { createDiagnosticCollection: () => ({ set() {}, clear() {}, dispose() {} }) },
    workspace: { getConfiguration: (sec) => ({ get: (k) => (sec === 'pyfix' ? settings : pythonSettings)[k] }) },
    commands: { registerCommand: (id, fn) => { registered[id] = fn; return { dispose() {} }; } },
    extensions: { getExtension: () => undefined },
  };
  return { vscode, registered, created, doc };
}

function fakeSpawn(lines) {
  return () => {
    const c = new EventEmitter();
    c.stdout = new PassThrough(); c.stderr = new PassThrough();
    c.stdin = { written: [], write(s) { this.written.push(JSON.parse(s)); } };
    c.kill = () => {};
    setImmediate(() => { lines.forEach((l) => c.stdout.write(JSON.stringify(l) + '\n')); setImmediate(() => c.emit('close', 0)); });
    c.stdinRef = c.stdin;
    fakeSpawn.last = c;
    return c;
  };
}

test('registers the PyFix commands', () => {
  const m = mockVscode();
  register(m.vscode, { subscriptions: [] });
  assert.deepStrictEqual(Object.keys(m.registered).sort(), ['pyfix.analyze', 'pyfix.run']);
});

test('package.json contributes the commands, shortcut and OPT-IN F5 override', () => {
  const pkg = require('../package.json');
  assert.ok(pkg.contributes.commands.some((c) => c.command === 'pyfix.run'));
  const f5 = pkg.contributes.keybindings.find((k) => k.key === 'f5');
  assert.match(f5.when, /config\.pyfix\.overrideF5/);
  assert.strictEqual(pkg.contributes.configuration.properties['pyfix.overrideF5'].default, false);
  assert.ok(pkg.contributes.keybindings.some((k) => k.key === 'ctrl+alt+f5'));
});

test('interpreter selection: explicit setting > Python extension > default path > "python"', async () => {
  let m = mockVscode({ settings: { pythonPath: '/explicit/py' } });
  assert.strictEqual(await selectInterpreter(m.vscode, {}), '/explicit/py');
  m = mockVscode();
  const getExt = () => ({ isActive: true, exports: { settings: { getExecutionDetails: () => ({ execCommand: ['/venv/bin/python'] }) } } });
  assert.strictEqual(await selectInterpreter(m.vscode, {}, getExt), '/venv/bin/python');
  m = mockVscode({ pythonSettings: { defaultInterpreterPath: '/opt/py' } });
  assert.strictEqual(await selectInterpreter(m.vscode, {}), '/opt/py');
  m = mockVscode();
  assert.strictEqual(await selectInterpreter(m.vscode, {}), 'python');
});

test('no active python file -> warning, nothing spawned', async () => {
  const m = mockVscode({ active: 'none' });
  const api = register(m.vscode, { subscriptions: [] }, { spawnFn: () => { throw new Error('must not spawn'); } });
  assert.strictEqual((await api.runCommand('run')).status, 'no_file');
});

test('approving a repair writes approve:true, refusing execution opens no terminal', async () => {
  const m = mockVscode({ answers: ['Apply repair', undefined] });
  const lines = [
    { type: 'request', id: 1, request: 'approve_repair', proposal: { what_happened: 'w', confidence: 'HIGH', changes: [{ description: 'd', diff: '-a\n+b' }] } },
    { type: 'event', event: 'repair_applied' },
    { type: 'event', event: 'done', ready_for_execution: true, success: true, stop_reason: 'clean' },
  ];
  const api = register(m.vscode, { subscriptions: [] }, { spawnFn: fakeSpawn(lines) });
  const res = await api.runCommand('run');
  assert.deepStrictEqual(fakeSpawn.last.stdin.written, [{ type: 'response', id: 1, approve: true }]);
  assert.strictEqual(res.status, 'execution_cancelled');
  assert.strictEqual(m.created.terminals.length, 0);
});

test('final permission opens a terminal using the selected interpreter (no shell string)', async () => {
  const m = mockVscode({ settings: { pythonPath: '/sel/py' }, answers: ['Execute'] });
  const lines = [{ type: 'event', event: 'done', ready_for_execution: true, success: true, stop_reason: 'clean' }];
  const api = register(m.vscode, { subscriptions: [] }, { spawnFn: fakeSpawn(lines) });
  const res = await api.runCommand('run');
  assert.strictEqual(res.status, 'executed_in_terminal');
  assert.strictEqual(m.created.terminals[0].shellPath, '/sel/py');
  assert.deepStrictEqual(m.created.terminals[0].shellArgs, ['/w/t.py']);
});

test('unresolved issues are surfaced and nothing is executed when the file is not ready', async () => {
  const m = mockVscode();
  const lines = [
    { type: 'event', event: 'unresolved', issue: { line: 1, message: 'm', confidence: 'UNKNOWN' } },
    { type: 'event', event: 'done', ready_for_execution: false, success: false, stop_reason: 'blocked_by_unresolved_issue' },
  ];
  const api = register(m.vscode, { subscriptions: [] }, { spawnFn: fakeSpawn(lines) });
  const res = await api.runCommand('run');
  assert.strictEqual(res.status, 'not_ready');
  assert.strictEqual(m.created.terminals.length, 0);
});

test('engine failure is reported, never treated as consent', async () => {
  const m = mockVscode();
  const lines = [{ type: 'event', event: 'error', message: 'No module named pyfix' }];
  const api = register(m.vscode, { subscriptions: [] }, { spawnFn: fakeSpawn(lines) });
  assert.strictEqual((await api.runCommand('run')).status, 'error');
});
