'use strict';
const vscode = require('vscode');
const core = require('./lib/core');

function activate(context) {
  return core.register(vscode, context);
}

function deactivate() {}

module.exports = { activate, deactivate };
