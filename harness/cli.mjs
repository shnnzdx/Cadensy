#!/usr/bin/env node
import { existsSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { findFeature, loadFeatureMap, planImpact, summarizeFeature, validateFeatureMap } from './harness-lib.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const map = loadFeatureMap(root)
const validation = validateFeatureMap({ root, map })

function fail(message) {
  console.error(message)
  process.exitCode = 1
}

function requireValidMap() {
  if (validation.ok) return true
  fail(`Harness feature map is invalid:\n- ${validation.errors.join('\n- ')}`)
  return false
}

function usage() {
  console.log('Usage: node harness/cli.mjs impact [repo-relative-path ...]')
  console.log('       node harness/cli.mjs <list|validate|doctor|verify|runtime> [feature-id] [--run]')
}

function trackedChanges() {
  const result = spawnSync('git', ['diff', '--name-only', '--no-renames', '-z', 'HEAD', '--'], {
    cwd: root, encoding: 'utf8',
  })
  if (result.error) throw result.error
  if (result.status !== 0) throw new Error(result.stderr.trim() || 'git diff failed')
  return result.stdout.split('\0').filter(Boolean)
}

function reportCommand(command) {
  return command.map(part => /\s/.test(part) ? JSON.stringify(part) : part).join(' ')
}

function run(command) {
  console.log(`Running: ${reportCommand(command)}`)
  const result = spawnSync(command[0], command.slice(1), { cwd: root, stdio: 'inherit', shell: false })
  if (result.error) throw result.error
  if (result.status !== 0) process.exitCode = result.status || 1
}

function selectedFeature(args) {
  const id = args.find(arg => arg !== '--run')
  if (!id) {
    fail('A feature id is required. Run `node harness/cli.mjs list`.')
    return null
  }
  const feature = findFeature(map, id)
  if (!feature) {
    fail(`Unknown feature: ${id}. Run \`node harness/cli.mjs list\`.`)
    return null
  }
  return feature
}

const [command, ...args] = process.argv.slice(2)
try {
  switch (command) {
    case 'validate':
      if (requireValidMap()) console.log(`Harness feature map valid (${map.features.length} features).`)
      break
    case 'list':
      if (requireValidMap()) console.log(JSON.stringify(map.features.map(summarizeFeature), null, 2))
      break
    case 'impact': {
      if (!requireValidMap()) break
      if (args.some(arg => !arg || arg.startsWith('-'))) {
        fail('impact accepts repository-relative paths only. No checks can run.')
        break
      }
      const paths = args.length
        ? args.map(path => path.replaceAll('\\', '/').replace(/^\.\//, ''))
        : trackedChanges()
      console.log(JSON.stringify({
        scope: args.length ? 'explicit paths' : 'tracked changes against HEAD',
        ...planImpact(map, paths),
      }, null, 2))
      break
    }
    case 'doctor':
      if (!requireValidMap()) break
      console.log(JSON.stringify({
        feature_map: 'valid',
        node: process.version,
        frontend_dependencies: existsSync(resolve(root, 'frontend/node_modules')),
        trip_dependencies: existsSync(resolve(root, 'trip/node_modules')),
        backend_venv_windows: existsSync(resolve(root, 'backend/.venv/Scripts/python.exe')),
        note: 'Doctor never reads environment files or secrets. Runtime prerequisites remain feature-specific.',
      }, null, 2))
      break
    case 'verify': {
      if (!requireValidMap()) break
      const feature = selectedFeature(args)
      if (!feature) break
      if (!args.includes('--run')) {
        console.log(JSON.stringify({ feature: summarizeFeature(feature), planned_checks: feature.checks.map(check => ({ id: check.id, command: reportCommand(check.command), requires: check.requires })) }, null, 2))
        console.log('No check ran. Add --run to execute only the declared targeted checks.')
        break
      }
      for (const check of feature.checks) run(check.command)
      break
    }
    case 'runtime': {
      if (!requireValidMap()) break
      const feature = selectedFeature(args)
      if (!feature || !feature.runtime) {
        if (feature) fail(`${feature.id} has no runtime driver in Harness V1.`)
        break
      }
      if (!args.includes('--run')) {
        console.log(JSON.stringify({ feature: feature.id, runtime: feature.runtime, action: 'NOT RUN: add --run after reviewing local prerequisites.' }, null, 2))
        break
      }
      run(feature.runtime.command)
      break
    }
    default:
      usage()
      process.exitCode = 1
  }
} catch (error) {
  fail(`Harness command failed: ${error.message}`)
}
