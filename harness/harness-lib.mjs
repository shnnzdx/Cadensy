import { existsSync, readFileSync, statSync } from 'node:fs'
import { resolve, relative } from 'node:path'

const FEATURE_ID = /^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)+$/
const ALLOWED_EXECUTABLES = new Set(['node', 'python', 'powershell'])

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
    for (const required of ['purpose', 'recovery']) {
      if (typeof feature[required] !== 'string' || !feature[required]) errors.push(`${label} is missing ${required}`)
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
    purpose: feature.purpose,
    checks: feature.checks.map(check => check.id),
    runtime: feature.runtime?.kind || null,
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
      matched,
      checks: feature.checks.map(check => check.id),
      preview: ['node', 'harness/cli.mjs', 'verify', feature.id],
    })
  }
  return { features, unmapped: [...remaining], checks_run: false }
}
