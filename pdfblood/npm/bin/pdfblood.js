#!/usr/bin/env node
// Starts the pdfblood program for this computer. It is in a package of its own, one for each kind of computer, of which npm
// installs the one that fits: nothing else is downloaded and no install script runs.
'use strict'
const { spawn } = require('node:child_process')
const { accessSync, chmodSync, constants } = require('node:fs')
const path = require('node:path')

const kind = `${process.platform}-${process.arch}`
// npm takes no package with the plain name for Windows, so that one is in the scope of the owner
const name = (kind === 'win32-x64' ? '@ohernandezdev/' : '') + `pdfblood-${kind}`
const program = process.platform === 'win32' ? 'pdfblood.exe' : 'pdfblood'

function find () {
  // where npm puts it: beside this package, or inside it. To look there first costs less than to resolve a name.
  for (const folder of [path.join(__dirname, '..', '..', name), path.join(__dirname, '..', 'node_modules', name)]) {
    const file = path.join(folder, program)
    try {
      accessSync(file, constants.X_OK)
      return file
    } catch { /* not here */ }
  }
  let file
  try {
    file = path.join(path.dirname(require.resolve(`${name}/package.json`)), program)
  } catch {
    missing()
  }
  // some unpackers drop the executable bit
  try { chmodSync(file, 0o755) } catch { /* starting it says what is wrong */ }
  return file
}

function missing () {
  const kinds = Object.keys(require('../package.json').optionalDependencies || {}).map((n) => n.replace(/^.*pdfblood-/, ''))
  if (kinds.includes(kind)) {
    console.error(`pdfblood: the package ${name}, which holds the program for this computer, is not installed`)
    console.error('npm leaves it out with --omit=optional or --no-optional, and with a lock file or a node_modules folder made on another kind of computer')
    console.error('next: npm install --include=optional pdfblood')
  } else {
    console.error(`pdfblood: there is no pdfblood for ${kind} (there is one for ${kinds.join(', ')})`)
    if (kind === 'darwin-x64') console.error('on a Mac with Apple silicon, use a Node.js built for arm64: this one is built for Intel')
    else console.error('next: use a computer or container of one of those kinds, or build pdfblood from source')
  }
  process.exit(1)
}

const binary = find()

const env = { ...process.env }
// pdfblood offers commands to run next: they must start it the way this one did
if (!env.PDFBLOOD_COMMAND && __dirname.includes(`${path.sep}_npx${path.sep}`)) {
  env.PDFBLOOD_COMMAND = 'npx -y pdfblood'
}

const child = spawn(binary, process.argv.slice(2), { stdio: 'inherit', env })
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
  process.on(signal, () => child.kill(signal))
}
child.on('error', (error) => {
  console.error(`pdfblood: cannot start ${binary}: ${error.message}`)
  process.exit(1)
})
child.on('exit', (code, signal) => {
  process.exit(signal ? 128 + (require('node:os').constants.signals[signal] || 0) : code)
})
