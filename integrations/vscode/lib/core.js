'use strict';
// Command logic with `vscode` injected, so it can be unit-tested without VS Code.
const path = require('path');
const { PyFixSession } = require('./protocol');

async function selectInterpreter(vscode, uri, getExt = (id) => vscode.extensions.getExtension(id)) {
  const cfg = vscode.workspace.getConfiguration('pyfix', uri);
  const explicit = (cfg.get('pythonPath') || '').trim();
  if (explicit) return explicit;                              // 1. PyFix setting
  try {                                                       // 2. interpreter selected in the Python extension
    const ext = getExt('ms-python.python');
    if (ext) {
      const api = ext.isActive ? ext.exports : await ext.activate();
      const details = api && api.settings && api.settings.getExecutionDetails
        ? api.settings.getExecutionDetails(uri) : null;
      if (details && details.execCommand && details.execCommand[0]) return details.execCommand[0];
    }
  } catch (_) { /* fall through */ }
  const dflt = vscode.workspace.getConfiguration('python', uri).get('defaultInterpreterPath');
  return (dflt && String(dflt).trim()) || 'python';           // 3. never silently replace the user's env
}

function activeDoc(vscode) {
  const ed = vscode.window.activeTextEditor;
  if (!ed || ed.document.languageId !== 'python' || ed.document.isUntitled) return null;
  return ed.document;
}

function register(vscode, context, deps = {}) {
  const out = vscode.window.createOutputChannel('PyFix');
  const diagnostics = vscode.languages.createDiagnosticCollection('pyfix');
  const spawnFn = deps.spawnFn;
  const state = { session: null };
  context.subscriptions.push(out, diagnostics);

  function showUnresolved(doc, issues) {
    const list = issues.map((i) => {
      const line = Math.max((i.line || 1) - 1, 0);
      const d = new vscode.Diagnostic(new vscode.Range(line, 0, line, 1000),
        `${i.message} (PyFix: no automatic repair, confidence ${i.confidence})`, vscode.DiagnosticSeverity.Warning);
      d.source = 'PyFix';
      return d;
    });
    diagnostics.set(doc.uri, list);
  }

  async function runCommand(mode) {
    const doc = activeDoc(vscode);
    if (!doc) { vscode.window.showWarningMessage('PyFix: open a saved Python file first.'); return { status: 'no_file' }; }
    if (doc.isDirty && !(await doc.save())) return { status: 'unsaved' };
    const python = await selectInterpreter(vscode, doc.uri, deps.getExt);
    const cfg = vscode.workspace.getConfiguration('pyfix', doc.uri);
    const engineMode = cfg.get('executionMode') === 'engine' && mode === 'run';
    const timeout = Number(cfg.get('timeout') || 0);
    const cwd = path.dirname(doc.fileName);
    diagnostics.clear();
    out.clear(); out.show(true);
    out.appendLine(`PyFix ${mode}: ${doc.fileName}\nInterpreter: ${python}`);
    const unresolved = [];
    let applied = 0;
    let cancelled = false;

    return vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: 'PyFix', cancellable: true },
      async (progress, token) => {
        const session = new PyFixSession({ python, file: doc.fileName, noExecute: !engineMode, timeout, cwd, spawnFn });
        state.session = session;
        token.onCancellationRequested(() => { cancelled = true; session.cancel(); });
        const ask = async (message, detail, ...buttons) => {
          if (cancelled) return undefined;
          return vscode.window.showInformationMessage(message, { modal: true, detail }, ...buttons);
        };
        const final = await session.run({
          onEvent: (m) => {
            if (m.event === 'repair_applied') applied++;
            if (m.event === 'unresolved') unresolved.push(m.issue);
            if (m.event === 'execution_output') out.append(m.text);
            if (m.event === 'static_issues') (m.issues || []).forEach((i) => out.appendLine(`  line ${i.line}: ${i.message} [${i.confidence}]`));
            if (m.event === 'issue') out.appendLine(`[ISSUE ${m.number}] ${m.candidate.what}`);
            if (m.event === 'partial_analysis') (m.possible || []).forEach((p) => out.appendLine(`  possible (line ${p.line}): ${p.message}`));
          },
          onRequest: async (m) => {
            if (m.request === 'approve_repair') {
              const p = m.proposal;
              const diff = p.changes.map((c) => c.diff).join('\n');
              out.appendLine(`\n${p.changes.map((c) => c.description).join('; ')}\n${diff}`);
              return (await ask(`PyFix: ${p.what_happened}`, `${diff}\n\nConfidence: ${p.confidence}`, 'Apply repair')) === 'Apply repair';
            }
            if (m.request === 'continue') {
              return (await ask('PyFix cannot fix this automatically and will not invent a fix.',
                `${m.issue.message}\n\nContinue searching for other independent errors?`, 'Continue')) === 'Continue';
            }
            if (m.request === 'approve_execution') {
              return (await ask('PyFix: execute the program?', 'Running a program can have side effects.', 'Execute')) === 'Execute';
            }
            return false;
          },
        });
        if (cancelled) { out.appendLine('Cancelled by the user.'); return { status: 'cancelled', applied }; }
        if (final.event === 'error') {
          vscode.window.showErrorMessage(`PyFix could not run: ${final.message} (is PyFix installed for ${python}?)`);
          return { status: 'error', message: final.message };
        }
        if (unresolved.length) showUnresolved(doc, unresolved);
        if (mode === 'analyze') return { status: 'analyzed', applied, unresolved: unresolved.length };
        if (engineMode) return { status: final.stop_reason, applied, success: final.success };
        if (!final.ready_for_execution) {
          vscode.window.showWarningMessage(`PyFix: file not ready to run (${final.stop_reason}). Nothing was executed.`);
          return { status: 'not_ready', applied };
        }
        const go = await vscode.window.showInformationMessage(
          `PyFix: ${applied} repair(s) applied, syntax validation passed. Execute ${path.basename(doc.fileName)}?`,
          { modal: true, detail: 'Running a program can have side effects. It will run in a VS Code terminal with the selected interpreter.' },
          'Execute');
        if (go !== 'Execute') { out.appendLine('Execution cancelled; repairs remain saved.'); return { status: 'execution_cancelled', applied }; }
        const term = vscode.window.createTerminal({ name: `PyFix: ${path.basename(doc.fileName)}`, shellPath: python, shellArgs: [doc.fileName], cwd });
        term.show();
        return { status: 'executed_in_terminal', applied };
      });
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('pyfix.run', () => runCommand('run')),
    vscode.commands.registerCommand('pyfix.analyze', () => runCommand('analyze')),
  );
  return { runCommand, selectInterpreter: (uri) => selectInterpreter(vscode, uri, deps.getExt), state };
}

module.exports = { register, selectInterpreter };
