import { existsSync, readFileSync, statSync } from 'node:fs'
import { resolve, relative } from 'node:path'

const FEATURE_ID = /^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)+$/
const ALLOWED_EXECUTABLES = new Set(['node', 'python', 'powershell'])

export const EVIDENCE_TIERS = Object.freeze({
  copy_or_narrow_bug: Object.freeze({
    label: 'Copy, visual fix or narrow bug',
    rank: 1,
    required_evidence: Object.freeze([
      'Focused check covering the changed surface',
      'Regression test for recurring bugs',
    ]),
  }),
  feature_or_ownership: Object.freeze({
    label: 'Feature or ownership change',
    rank: 2,
    required_evidence: Object.freeze([
      'Short decision in its task home',
      'Affected contract tests',
      'Targeted CI verification',
    ]),
  }),
  planner_behavior: Object.freeze({
    label: 'Planner behavior',
    rank: 3,
    required_evidence: Object.freeze([
      'Fixed deterministic evaluation cases',
      'Failure breakdown',
      'Cost comparison against baseline',
    ]),
  }),
  identity_privacy_or_schema: Object.freeze({
    label: 'Identity, privacy or schema',
    rank: 4,
    required_evidence: Object.freeze([
      'Negative and adversarial test cases',
      'Security or privacy review',
      'Recovery or rollback evidence',
    ]),
  }),
})

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function safeRelativePath(value) {
  return typeof value === 'string'
    && value.length > 0
    && !value.startsWith('/')
    && !value.startsWith('\\')
    && !value.split('/').includes('..')
    && !value.split('\\').includes('..')
}

function resolveTrackedFile(root, path) {
  if (!safeRelativePath(path)) return null
  const full = resolve(root, path)
  const relation = relative(root, full)
  if (relation.startsWith('..') || relation === '') return null
  return full
}

function ensureAnchoredFile({ root, entry, label, errors }) {
  if (!isRecord(entry) || !safeRelativePath(entry.path) || typeof entry.needle !== 'string' || !entry.needle) {
    errors.push(`${label} must have a relative path and non-empty needle`)
    return
  }
  const file = resolveTrackedFile(root, entry.path)
  if (!file || !existsSync(file) || !statSync(file).isFile()) {
    errors.push(`${label} path is missing: ${entry.path}`)
    return
  }
  if (!readFileSync(file, 'utf8').includes(entry.needle)) {
    errors.push(`${label} anchor is missing from ${entry.path}: ${entry.needle}`)
  }
}

function ensureCommand({ root, command, label, errors }) {
  if (!isRecord(command) || typeof command.id !== 'string' || !command.id || command.kind !== 'targeted-test') {
    errors.push(`${label} must identify a targeted test`)
    return
  }
  if (!Array.isArray(command.command) || command.command.length < 2 || command.command.some(part => typeof part !== 'string' || !part)) {
    errors.push(`${label} command must be a non-empty argument array`)
    return
  }
  if (!ALLOWED_EXECUTABLES.has(command.command[0])) {
    errors.push(`${label} executable is not an approved harness executable: ${command.command[0]}`)
  }
  for (const part of command.command.slice(1)) {
    if (/^(?:[\w.-]+\/)+[\w.-]+\.(?:mjs|js|py|ps1)$/.test(part)) {
      const file = resolveTrackedFile(root, part)
      if (!file || !existsSync(file)) errors.push(`${label} references a missing command path: ${part}`)
    }
  }
  if (!Array.isArray(command.requires) || command.requires.length === 0 || command.requires.some(item => typeof item !== 'string' || !item)) {
    errors.push(`${label} must declare prerequisites`)
  }
}

function ensureRuntime({ root, runtime, label, errors }) {
  if (!isRecord(runtime) || runtime.kind !== 'owned-disposable-runtime') {
    errors.push(`${label} runtime must be an owned disposable runtime`)
    return
  }
  ensureCommand({ root, command: { ...runtime, id: 'runtime', kind: 'targeted-test' }, label: `${label} runtime`, errors })
  if (runtime.command?.[0] !== 'powershell') errors.push(`${label} runtime must invoke its guarded PowerShell driver directly`)
  const safety = runtime.safety
  if (!isRecord(safety)
    || safety.local_only !== true
    || safety.refuses_existing_database !== true
    || safety.cleans_only_owned_resources !== true
    || typeof safety.database_pattern !== 'string'
    || !safety.database_pattern) {
    errors.push(`${label} runtime safety declaration is incomplete`)
  }
}

export function validateFeatureMap({ root, map }) {
  const errors = []
  if (!isRecord(map) || map.version !== 1 || !Array.isArray(map.features) || map.features.length === 0) {
    return { ok: false, errors: ['feature map must be version 1 with at least one feature'] }
  }
  const seen = new Set()
  for (const feature of map.features) {
    const label = `feature ${feature?.id ?? '<unknown>'}`
    if (!isRecord(feature) || !FEATURE_ID.test(feature.id || '') || seen.has(feature.id)) {
      errors.push(`${label} has an invalid or duplicate id`)
      continue
    }
    seen.add(feature.id)
    for (const required of ['owner', 'purpose', 'recovery']) {
      if (typeof feature[required] !== 'string' || !feature[required].trim()) errors.push(`${label} is missing ${required}`)
    }
    const taskHomePath = resolveTrackedFile(root, feature.task_home)
    if (!taskHomePath || !existsSync(taskHomePath)) {
      errors.push(`${label} task_home is missing or invalid: ${feature.task_home ?? '<missing>'}`)
    }
    if (typeof feature.evidence_tier !== 'string' || !Object.hasOwn(EVIDENCE_TIERS, feature.evidence_tier)) {
      errors.push(`${label} has an invalid evidence_tier: ${feature.evidence_tier ?? '<missing>'}`)
    }
    for (const collection of ['entrypoints', 'tests', 'checks', 'invariants']) {
      if (!Array.isArray(feature[collection]) || feature[collection].length === 0) errors.push(`${label} must have ${collection}`)
    }
    for (const [index, entry] of (feature.entrypoints || []).entries()) ensureAnchoredFile({ root, entry, label: `${label} entrypoint #${index + 1}`, errors })
    for (const [index, test] of (feature.tests || []).entries()) ensureAnchoredFile({ root, entry: test, label: `${label} test #${index + 1}`, errors })
    for (const [index, check] of (feature.checks || []).entries()) ensureCommand({ root, command: check, label: `${label} check #${index + 1}`, errors })
    if (feature.runtime !== undefined) ensureRuntime({ root, runtime: feature.runtime, label, errors })
    if ((feature.invariants || []).some(invariant => typeof invariant !== 'string' || !invariant)) errors.push(`${label} has an invalid invariant`)
  }
  return { ok: errors.length === 0, errors }
}

export function loadFeatureMap(root) {
  return JSON.parse(readFileSync(resolve(root, 'harness/feature-map.json'), 'utf8'))
}

export function findFeature(map, id) {
  return map.features.find(feature => feature.id === id) || null
}

export function summarizeFeature(feature) {
  return {
    id: feature.id,
    owner: feature.owner,
    task_home: feature.task_home,
    evidence_tier: feature.evidence_tier,
    purpose: feature.purpose,
    checks: feature.checks.map(check => check.id),
    runtime: feature.runtime?.kind || null,
  }
}

export function requiredEvidenceForTiers(tiers) {
  const valid = [...new Set(tiers.filter(tier => Object.hasOwn(EVIDENCE_TIERS, tier)))]
  if (!valid.length) return { highest_evidence_tier: null, required_evidence: [] }
  const maxRank = Math.max(...valid.map(tier => EVIDENCE_TIERS[tier].rank))
  const highestTiers = valid.filter(tier => EVIDENCE_TIERS[tier].rank === maxRank)
  const checklist = []
  for (const tier of highestTiers) {
    for (const item of EVIDENCE_TIERS[tier].required_evidence) {
      if (!checklist.includes(item)) checklist.push(item)
    }
  }
  return {
    highest_evidence_tier: highestTiers[0],
    required_evidence: checklist,
  }
}

export function planImpact(map, paths) {
  const remaining = new Set(paths)
  const features = []
  for (const feature of map.features) {
    const anchors = [...feature.entrypoints, ...feature.tests]
    const matched = [...new Set(anchors.map(entry => entry.path).filter(path => paths.includes(path)))]
    if (!matched.length) continue
    for (const path of matched) remaining.delete(path)
    features.push({
      id: feature.id,
      owner: feature.owner,
      task_home: feature.task_home,
      evidence_tier: feature.evidence_tier,
      matched,
      checks: feature.checks.map(check => check.id),
      preview: ['node', 'harness/cli.mjs', 'verify', feature.id],
    })
  }
  const { highest_evidence_tier, required_evidence } = requiredEvidenceForTiers(
    features.map(feature => feature.evidence_tier)
  )
  return {
    features,
    unmapped: [...remaining],
    highest_evidence_tier,
    required_evidence,
    checks_run: false,
  }
}

export function reportCommand(command) {
  return command.map(part => (/\s/.test(part) ? JSON.stringify(part) : part)).join(' ')
}

export function inspectDoctor({ root, exists = existsSync, nodeVersion = process.version }) {
  const backendVenvWindows = exists(resolve(root, 'backend/.venv/Scripts/python.exe'))
  const backendVenvPosix = exists(resolve(root, 'backend/.venv/bin/python'))
  return {
    feature_map: 'valid',
    node: nodeVersion,
    frontend_dependencies: exists(resolve(root, 'frontend/node_modules')),
    trip_dependencies: exists(resolve(root, 'trip/node_modules')),
    backend_venv: backendVenvWindows || backendVenvPosix,
    backend_venv_windows: backendVenvWindows,
    backend_venv_posix: backendVenvPosix,
    note: 'Doctor never reads environment files or secrets. Runtime prerequisites remain feature-specific.',
  }
}

export function evaluateCheckPrerequisite({
  check,
  platform = process.platform,
  executableAvailable = () => true,
}) {
  const requires = Array.isArray(check.requires) ? check.requires : []
  if (platform !== 'win32' && requires.some(item => /\bwindows\b/i.test(item))) {
    return { ready: false, reason: 'Skipped on non-Windows platform (requires Windows prerequisite).' }
  }
  const executable = check.command?.[0]
  if (executable && !executableAvailable(executable)) {
    return { ready: false, reason: `Missing executable prerequisite: ${executable}` }
  }
  return { ready: true, reason: null }
}

export function runVerifyChecks({
  feature,
  runner,
  evaluatePrereq = evaluateCheckPrerequisite,
  selectedCheckIds = null,
  failFast = false,
  now = () => new Date(),
}) {
  const selected = selectedCheckIds && selectedCheckIds.length > 0 ? new Set(selectedCheckIds) : null
  const results = []
  let hasFailure = false

  for (const check of feature.checks) {
    const commandText = reportCommand(check.command)
    if (selected && !selected.has(check.id)) {
      results.push({
        id: check.id,
        status: 'SKIPPED',
        command: commandText,
        exit_code: null,
        reason: 'Not selected by --check filter.',
      })
      continue
    }
    if (failFast && hasFailure) {
      results.push({
        id: check.id,
        status: 'SKIPPED',
        command: commandText,
        exit_code: null,
        reason: 'Skipped after prior check failure (--fail-fast).',
      })
      continue
    }
    const prereq = evaluatePrereq({ check })
    if (!prereq.ready) {
      results.push({
        id: check.id,
        status: 'SKIPPED',
        command: commandText,
        exit_code: null,
        reason: prereq.reason || 'Missing local prerequisite.',
      })
      continue
    }
    const outcome = runner(check)
    if (outcome.error && outcome.error.code === 'ENOENT') {
      results.push({
        id: check.id,
        status: 'SKIPPED',
        command: commandText,
        exit_code: null,
        reason: `Missing executable prerequisite: ${check.command[0]}`,
      })
      continue
    }
    if (outcome.error) {
      hasFailure = true
      results.push({
        id: check.id,
        status: 'FAILED',
        command: commandText,
        exit_code: 1,
        reason: outcome.error.message || 'Check execution error.',
      })
      continue
    }
    if (outcome.status === 0) {
      results.push({
        id: check.id,
        status: 'PASSED',
        command: commandText,
        exit_code: 0,
        reason: null,
      })
    } else {
      hasFailure = true
      results.push({
        id: check.id,
        status: 'FAILED',
        command: commandText,
        exit_code: outcome.status ?? 1,
        reason: `Command exited with status ${outcome.status ?? 1}.`,
      })
    }
  }

  const passed = results.filter(row => row.status === 'PASSED').length
  const failed = results.filter(row => row.status === 'FAILED').length
  const skipped = results.filter(row => row.status === 'SKIPPED').length

  return {
    feature_id: feature.id,
    owner: feature.owner,
    task_home: feature.task_home,
    evidence_tier: feature.evidence_tier,
    run_at: now().toISOString(),
    summary: {
      passed,
      failed,
      skipped,
      total: results.length,
    },
    checks: results,
  }
}
