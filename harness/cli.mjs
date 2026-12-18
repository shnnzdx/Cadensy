#!/usr/bin/env node
import { spawnSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  EVIDENCE_TIERS,
  evaluateCheckPrerequisite,
  findFeature,
  inspectDoctor,
  loadFeatureMap,
  planImpact,
  reportCommand,
  runVerifyChecks,
  summarizeFeature,
  validateFeatureMap,
} from './harness-lib.mjs'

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
  console.log('       node harness/cli.mjs <list|validate|doctor|verify|runtime> [feature-id] [--run] [--check <id>] [--fail-fast]')
}

function trackedChanges() {
  const result = spawnSync('git', ['diff', '--name-only', '--no-renames', '-z', 'HEAD', '--'], {
    cwd: root, encoding: 'utf8',
  })
  if (result.error) throw result.error
  if (result.status !== 0) throw new Error(result.stderr.trim() || 'git diff failed')
  return result.stdout.split('\0').filter(Boolean)
}

function run(command) {
  console.log(`Running: ${reportCommand(command)}`)
  const result = spawnSync(command[0], command.slice(1), { cwd: root, stdio: 'inherit', shell: false })
  if (result.error) throw result.error
  if (result.status !== 0) process.exitCode = result.status || 1
}

function parseVerifyArgs(args) {
  let featureId = null
  let shouldRun = false
  let failFast = false
  const selectedCheckIds = []
  for (let i = 0; i < args.length; i += 1) {
    const arg = args[i]
    if (arg === '--run') {
      shouldRun = true
    } else if (arg === '--fail-fast') {
      failFast = true
    } else if (arg === '--check') {
      const next = args[i + 1]
      if (!next || next.startsWith('-')) {
        throw new Error('--check requires a check id.')
      }
      selectedCheckIds.push(next)
      i += 1
    } else if (arg.startsWith('--check=')) {
      const value = arg.slice('--check='.length)
      if (!value) throw new Error('--check requires a check id.')
      selectedCheckIds.push(value)
    } else if (arg.startsWith('-')) {
      throw new Error(`Unknown verify flag: ${arg}`)
    } else if (!featureId) {
      featureId = arg
    }
  }
  return { featureId, shouldRun, failFast, selectedCheckIds }
}

function selectedFeatureById(id) {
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

function selectedFeature(args) {
  return selectedFeatureById(args.find(arg => arg !== '--run'))
}

const executableCache = new Map()
function isExecutableAvailable(executable) {
  if (executableCache.has(executable)) return executableCache.get(executable)
  const probeArgs = executable === 'powershell' ? ['-NoProfile', '-Command', '$PSVersionTable.PSVersion.Major'] : ['--version']
  const probe = spawnSync(executable, probeArgs, { cwd: root, stdio: 'ignore', shell: false })
  const available = !probe.error || probe.error.code !== 'ENOENT'
  executableCache.set(executable, available)
  return available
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
      console.log(JSON.stringify(inspectDoctor({ root }), null, 2))
      break
    case 'verify': {
      if (!requireValidMap()) break
      const parsed = parseVerifyArgs(args)
      const feature = selectedFeatureById(parsed.featureId)
      if (!feature) break
      if (!parsed.shouldRun) {
        console.log(JSON.stringify({
          feature: summarizeFeature(feature),
          required_evidence: EVIDENCE_TIERS[feature.evidence_tier].required_evidence,
          planned_checks: feature.checks.map(check => ({
            id: check.id,
            command: reportCommand(check.command),
            requires: check.requires,
          })),
        }, null, 2))
        console.log('No check ran. Add --run to execute only the declared targeted checks.')
        break
      }
      const report = runVerifyChecks({
        feature,
        selectedCheckIds: parsed.selectedCheckIds,
        failFast: parsed.failFast,
        evaluatePrereq: ({ check }) => evaluateCheckPrerequisite({
          check,
          executableAvailable: isExecutableAvailable,
        }),
        runner: (check) => {
          console.log(`Running [${check.id}]: ${reportCommand(check.command)}`)
          return spawnSync(check.command[0], check.command.slice(1), {
            cwd: root,
            stdio: 'inherit',
            shell: false,
          })
        },
      })
      console.log('\nVerification summary:')
      console.log(JSON.stringify(report, null, 2))
      if (report.summary.failed > 0) {
        process.exitCode = 1
      }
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
