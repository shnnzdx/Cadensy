import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import test from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  EVIDENCE_TIERS,
  evaluateCheckPrerequisite,
  inspectDoctor,
  loadFeatureMap,
  planImpact,
  runVerifyChecks,
  validateFeatureMap,
} from './harness-lib.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('the checked-in feature map anchors every selected slice to real source and checks', () => {
  const result = validateFeatureMap({ root, map: loadFeatureMap(root) })
  assert.deepEqual(result, { ok: true, errors: [] })
})

test('a missing source anchor is rejected with an actionable diagnostic', () => {
  const map = structuredClone(loadFeatureMap(root))
  const directEditing = map.features.find(feature => feature.id === 'plan.direct-editing')
  directEditing.entrypoints[0].needle = 'this anchor must never exist'
  const result = validateFeatureMap({ root, map })
  assert.equal(result.ok, false)
  assert.match(result.errors.join('\n'), /anchor is missing from trip\/src\/final\/TripAppState\.jsx/)
})

test('a duplicate feature id is rejected before an agent can use an ambiguous map', () => {
  const map = structuredClone(loadFeatureMap(root))
  map.features[1].id = map.features[0].id
  const result = validateFeatureMap({ root, map })
  assert.equal(result.ok, false)
  assert.match(result.errors.join('\n'), /invalid or duplicate id/)
})

test('a runtime that loses its local-only declaration is rejected before it can be offered', () => {
  const map = structuredClone(loadFeatureMap(root))
  const durableConversation = map.features.find(feature => feature.id === 'assistant.durable-conversation')
  durableConversation.runtime.safety.local_only = false
  const result = validateFeatureMap({ root, map })
  assert.equal(result.ok, false)
  assert.match(result.errors.join('\n'), /runtime safety declaration is incomplete/)
})

test('impact retains every shared slice, deduplicates anchors and reports gaps', () => {
  const map = loadFeatureMap(root)
  const [first, second] = map.features
  const shared = first.entrypoints[0]
  second.tests.push(shared, shared)
  const result = planImpact(map, [shared.path, shared.path, 'unknown', 'unknown'])
  assert.deepEqual(result.features.map(item => item.id), [first.id, second.id])
  assert.deepEqual(result.features[1].matched, [shared.path])
  assert.deepEqual(result.unmapped, ['unknown'])
  assert.deepEqual(planImpact(map, []), {
    features: [],
    unmapped: [],
    highest_evidence_tier: null,
    required_evidence: [],
    checks_run: false,
  })
})

function impact(...args) {
  return spawnSync(process.execPath, ['harness/cli.mjs', 'impact', ...args], { cwd: root, encoding: 'utf8' })
}

test('impact accepts explicit Windows paths and returns a verify preview only', () => {
  const result = impact('.\\trip\\src\\final\\TripAppState.jsx', 'other file.md')
  assert.equal(result.status, 0, result.stderr)
  const plan = JSON.parse(result.stdout)
  assert.equal(plan.checks_run, false)
  assert.deepEqual(plan.unmapped, ['other file.md'])
  assert.deepEqual(plan.features[0].preview, ['node', 'harness/cli.mjs', 'verify', 'plan.direct-editing'])
})

test('impact refuses execution flags', () => {
  const result = impact('--run')
  assert.equal(result.status, 1)
  assert.match(result.stderr, /No checks can run/)
})

test('Planner impact routes intelligence, publication and evaluation seams to local checks', () => {
  const map = loadFeatureMap(root)
  const paths = [
    'backend/app/agents/planner_agent/optimization.py',
    'backend/app/domain/plans/generation_runs.py',
    'backend/evals/planner/checkpoint.py',
    'backend/app/agents/planner_agent/entity_resolution.py',
  ]
  const plan = planImpact(map, paths)
  assert.deepEqual(plan.unmapped, [])
  assert.deepEqual(plan.features.map(feature => feature.id), [
    'planner.intelligence-integrity', 'planner.publication-lifecycle', 'planner.evaluation-integrity',
    'planner.research-boundary',
  ])
  assert.equal(plan.checks_run, false)
  const evaluation = map.features.find(feature => feature.id === 'planner.evaluation-integrity')
  assert.equal(evaluation.runtime, undefined)
  assert.ok(evaluation.checks.every(check => check.command[0] === 'python'
    && check.command.includes('pytest') && !check.command.includes('--execute')))
})

test('core Planner source paths route to their owning verification slices', () => {
  const map = loadFeatureMap(root)
  const planner = 'backend/app/agents/planner_agent/'
  const plans = 'backend/app/domain/plans/'
  const evals = 'backend/evals/planner/'
  const cases = [
    ['planner.intelligence-integrity', [
      ...['runtime.py', 'tools.py', 'contracts.py', 'completion.py', 'effective_facts.py',
        'cost_model.py', 'opening_hours.py', 'snapshot.py', 'group_alternatives.py',
        'context_management.py', 'observer.py', 'handoff.py'].map(path => planner + path),
    ]],
    ['planner.publication-lifecycle', [
      plans + 'draft_mapping.py', plans + 'published_evidence.py',
      'trip/src/final/useGenerationRun.js', 'trip/tests/generation-lifecycle.test.mjs',
    ]],
    ['planner.evaluation-integrity', [
      ...['contracts.py', 'environment.py', 'trajectory.py', 'live_baseline.py', 'pa05a.py',
        'scenarios_pa05bc.py'].map(path => evals + path),
    ]],
    ['planner.research-boundary', [
      ...['evidence.py', 'semantic_verification.py', 'place_query.py', 'capabilities.py']
        .map(path => planner + path),
    ]],
  ]
  for (const [id, paths] of cases) {
    for (const path of paths) {
      const plan = planImpact(map, [path])
      assert.deepEqual(plan.unmapped, [], path)
      assert.ok(plan.features.some(feature => feature.id === id
        && feature.preview.at(-1) === id), path)
      assert.equal(plan.checks_run, false)
    }
  }
})

test('metadata validation rejects missing owner, broken task_home, or unknown evidence_tier', () => {
  const base = loadFeatureMap(root)

  const missingOwner = structuredClone(base)
  missingOwner.features[0].owner = '   '
  const r1 = validateFeatureMap({ root, map: missingOwner })
  assert.equal(r1.ok, false)
  assert.match(r1.errors.join('\n'), /missing owner/)

  const badTaskHome = structuredClone(base)
  badTaskHome.features[0].task_home = 'application_docs/tasks/does-not-exist/README.md'
  const r2 = validateFeatureMap({ root, map: badTaskHome })
  assert.equal(r2.ok, false)
  assert.match(r2.errors.join('\n'), /task_home is missing or invalid/)

  const badTier = structuredClone(base)
  badTier.features[0].evidence_tier = 'unknown_tier'
  const r3 = validateFeatureMap({ root, map: badTier })
  assert.equal(r3.ok, false)
  assert.match(r3.errors.join('\n'), /invalid evidence_tier/)
})

test('PE-10 inference protection slice routes paths and computes highest proportionate evidence tier', () => {
  const map = loadFeatureMap(root)
  const plan = planImpact(map, [
    'backend/app/domain/trips/probing_defense.py',
    'trip/src/final/TripAppState.jsx',
    'docs/unmapped-note.md',
  ])
  assert.equal(plan.checks_run, false)
  assert.deepEqual(plan.unmapped, ['docs/unmapped-note.md'])
  const pe10 = plan.features.find(item => item.id === 'privacy.inference-protection')
  assert.ok(pe10, 'privacy.inference-protection slice should match probing_defense.py')
  assert.equal(pe10.owner, 'Preferences & Privacy')
  assert.equal(pe10.task_home, 'application_docs/tasks/preference-experience-v2/01-core-delivery/README.md')
  assert.equal(pe10.evidence_tier, 'identity_privacy_or_schema')
  assert.equal(plan.highest_evidence_tier, 'identity_privacy_or_schema')
  assert.deepEqual(plan.required_evidence, [...EVIDENCE_TIERS.identity_privacy_or_schema.required_evidence])
})

test('runVerifyChecks classifies PASSED, FAILED, and SKIPPED checks with dated summary', () => {
  const feature = {
    id: 'privacy.inference-protection',
    owner: 'Preferences & Privacy',
    task_home: 'application_docs/tasks/preference-experience-v2/01-core-delivery/README.md',
    evidence_tier: 'identity_privacy_or_schema',
    checks: [
      { id: 'pass-check', command: ['node', '--test', 'a.test.mjs'], requires: ['Node 18+'] },
      { id: 'prereq-skip', command: ['python', '-m', 'pytest', 'b.py'], requires: ['Python 3.13'] },
      { id: 'fail-check', command: ['node', '--test', 'c.test.mjs'], requires: ['Node 18+'] },
      { id: 'after-fail-skip', command: ['node', '--test', 'd.test.mjs'], requires: ['Node 18+'] },
    ],
  }
  const fixedNow = () => new Date('2026-12-18T22:00:00.000Z')
  const report = runVerifyChecks({
    feature,
    failFast: true,
    now: fixedNow,
    evaluatePrereq: ({ check }) => evaluateCheckPrerequisite({
      check,
      platform: 'linux',
      executableAvailable: exe => exe !== 'python',
    }),
    runner: (check) => (check.id === 'pass-check' ? { status: 0 } : { status: 2 }),
  })
  assert.equal(report.run_at, '2026-12-18T22:00:00.000Z')
  assert.equal(report.owner, 'Preferences & Privacy')
  assert.deepEqual(report.summary, { passed: 1, failed: 1, skipped: 2, total: 4 })
  assert.deepEqual(report.checks.map(row => [row.id, row.status]), [
    ['pass-check', 'PASSED'],
    ['prereq-skip', 'SKIPPED'],
    ['fail-check', 'FAILED'],
    ['after-fail-skip', 'SKIPPED'],
  ])
  assert.match(report.checks[1].reason, /Missing executable prerequisite: python/)
  assert.match(report.checks[3].reason, /--fail-fast/)
})

test('evaluateCheckPrerequisite skips Windows-only checks on POSIX platforms', () => {
  const res = evaluateCheckPrerequisite({
    check: {
      id: 'win-only',
      command: ['python', '-m', 'pytest', 'backend/tests/windows/test_x.py'],
      requires: ['Windows for the PowerShell quoting boundary test'],
    },
    platform: 'linux',
    executableAvailable: () => true,
  })
  assert.equal(res.ready, false)
  assert.match(res.reason, /non-Windows/)
})

test('inspectDoctor detects both Windows and POSIX backend virtual environments', () => {
  const winOnly = inspectDoctor({
    root,
    exists: p => p.endsWith('Scripts\\python.exe') || p.endsWith('Scripts/python.exe'),
    nodeVersion: 'v22.13.0',
  })
  assert.equal(winOnly.backend_venv, true)
  assert.equal(winOnly.backend_venv_windows, true)
  assert.equal(winOnly.backend_venv_posix, false)

  const posixOnly = inspectDoctor({
    root,
    exists: p => p.endsWith('bin\\python') || p.endsWith('bin/python'),
    nodeVersion: 'v22.13.0',
  })
  assert.equal(posixOnly.backend_venv, true)
  assert.equal(posixOnly.backend_venv_windows, false)
  assert.equal(posixOnly.backend_venv_posix, true)

  const neither = inspectDoctor({
    root,
    exists: () => false,
    nodeVersion: 'v22.13.0',
  })
  assert.equal(neither.backend_venv, false)
  assert.equal(neither.backend_venv_windows, false)
  assert.equal(neither.backend_venv_posix, false)
})
