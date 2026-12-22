'use strict';
// Pure Node (no `vscode` import): spawns `<python> -m pyfix ide ...` and speaks the
// JSON-lines protocol. A request is answered `approve: true` ONLY when the handler
// resolves to exactly `true`; errors, rejections, cancellation and a closed
// process all mean refusal.
const { spawn } = require('child_process');

function buildArgs(file, python, { noExecute = true, timeout = 0 } = {}) {
  const args = ['-m', 'pyfix', 'ide', file, '--python', python];
  if (noExecute) args.push('--no-execute');
  if (timeout > 0) args.push('--timeout', String(timeout));
  return args;
}

class PyFixSession {
  constructor({ python, file, noExecute = true, timeout = 0, cwd, spawnFn = spawn }) {
    this.python = python;
    this.file = file;
    this.args = buildArgs(file, python, { noExecute, timeout });
    this.cwd = cwd;
    this.spawnFn = spawnFn;
    this.child = null;
  }

  cancel() {
    if (this.child && !this.child.killed) this.child.kill();
  }

  // handlers: { onEvent(msg), onRequest(msg) -> Promise<boolean> }
  run(handlers) {
    return new Promise((resolve) => {
      let buffer = '';
      let last = { event: 'error', message: 'PyFix ended without a result.' };
      let queue = Promise.resolve();
      let stderr = '';
      try {
        this.child = this.spawnFn(this.python, this.args, { cwd: this.cwd, shell: false });
      } catch (e) {
        return resolve({ event: 'error', message: String(e) });
      }
      const respond = (id, approve) => {
        try {
          this.child.stdin.write(JSON.stringify({ type: 'response', id, approve: approve === true }) + '\n');
        } catch (_) { /* process gone: nothing more to answer */ }
      };
      const handleLine = (line) => {
        if (!line.trim()) return;
        let msg;
        try { msg = JSON.parse(line); } catch (_) { return; }
        if (msg.type === 'event') {
          if (msg.event === 'done' || msg.event === 'error') last = msg;
          if (handlers.onEvent) handlers.onEvent(msg);
        } else if (msg.type === 'request') {
          // serialize requests: the engine blocks on each answer anyway
          queue = queue.then(async () => {
            let approve = false;
            try { approve = (await handlers.onRequest(msg)) === true; } catch (_) { approve = false; }
            respond(msg.id, approve);
          });
        }
      };
      this.child.stdout.on('data', (d) => {
        buffer += d.toString('utf8');
        let i;
        while ((i = buffer.indexOf('\n')) >= 0) {
          handleLine(buffer.slice(0, i));
          buffer = buffer.slice(i + 1);
        }
      });
      if (this.child.stderr) this.child.stderr.on('data', (d) => { stderr += d.toString('utf8'); });
      this.child.on('error', (e) => resolve({ event: 'error', message: String(e) }));
      this.child.on('close', async () => {
        await queue;
        if (buffer.trim()) handleLine(buffer);
        if (last.event === 'error' && stderr) last = { ...last, message: stderr.trim().slice(-500) };
        resolve(last);
      });
    });
  }
}

module.exports = { PyFixSession, buildArgs };
