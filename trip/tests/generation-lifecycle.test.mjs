import test from 'node:test'
import assert from 'node:assert/strict'
import { acceptGenerationResponse, generationIsActive, generationPhaseText, GenerationRequestScope } from '../src/final/useGenerationRun.js'
import { normalizeTripInvalidationScopes } from '../src/final/realtimeTripEvents.js'

test('generation state accepts newer versions and never regresses a terminal run', () => {
  const running = { run_id: 'a', state: 'running', state_version: 3, created_at: '2026-12-01' }
  const done = { ...running, state: 'succeeded', state_version: 4 }
  assert.equal(acceptGenerationResponse(running, { ...running, state_version: 2 }), running)
  assert.equal(acceptGenerationResponse(running, done), done)
  assert.equal(acceptGenerationResponse(done, { ...running, state_version: 5 }), done)
  const next = { run_id: 'b', state: 'queued', state_version: 1, created_at: '2026-12-02' }
  assert.equal(acceptGenerationResponse(done, next), next)
  assert.equal(acceptGenerationResponse(next, done), next)
  assert.equal(generationIsActive(next), true)
  assert.equal(generationIsActive(done), false)
})

test('generation invalidation is accepted and progress contains fixed semantic labels', () => {
  assert.deepEqual(normalizeTripInvalidationScopes(['generation', 'workspace']), ['generation', 'workspace'])
  assert.deepEqual(normalizeTripInvalidationScopes(['private']), ['trip'])
  assert.equal(Object.keys(generationPhaseText).length, 7)
})

test('delayed success, error and null obey context epochs and sequences', () => {
  const scope = new GenerationRequestScope()
  scope.select('A:member')
  const oldA = scope.begin()
  scope.select('B:member')
  const oldB = scope.begin()
  scope.select('A:member')
  const latest = scope.begin()
  const run = { run_id: 'one', state: 'running', state_version: 3 }
  assert.equal(scope.finish(latest, run), true)
  assert.equal(scope.finish(oldA, undefined, { status: 403 }), false)
  assert.equal(scope.finish(oldB, null), false)
  const delayed = scope.begin()
  const newer = scope.begin()
  scope.finish(newer, { ...run, state_version: 4 })
  assert.equal(scope.finish(delayed, null), false)
  assert.equal(scope.finish(delayed, undefined, { status: 404 }), false)
  assert.equal(scope.value.state_version, 4)
  assert.equal(scope.finish(scope.begin(), undefined, { status: 403 }), true)
  assert.equal(scope.value, null)
})

test('retry fences old polling and terminal states', () => {
  const scope = new GenerationRequestScope()
  scope.select('A:one')
  const old = { run_id: 'old', state: 'blocked', state_version: 5, created_at: '2026-01-01' }
  scope.finish(scope.begin(), old)
  const poll = scope.begin()
  const retry = scope.begin('action')
  assert.equal(scope.begin(), null)
  const next = { run_id: 'new', state: 'queued', state_version: 1, created_at: '2026-01-02' }
  scope.finish(retry, next)
  assert.equal(scope.finish(poll, old), false)
  scope.finish(scope.begin(), { ...next, state: 'succeeded', state_version: 3 })
  scope.finish(scope.begin(), { ...next, state_version: 2 })
  assert.equal(scope.value.state, 'succeeded')
  scope.select('A:other')
  assert.equal(scope.finish(retry, next), false)
})

test('latest status updates authorization on an unchanged terminal version', () => {
  const scope = new GenerationRequestScope()
  scope.select('trip:organizer')
  const original = { run_id: 'run', state: 'succeeded', state_version: 8,
    disclosures: ['PREFERENCES_INCOMPLETE'], safe_reason_code: null,
    cancellation_available: false, retry_available: true, attempt_limit_reached: false }
  scope.finish(scope.begin(), original)
  const old = scope.begin()
  const latest = scope.begin()
  scope.finish(latest, { ...original, disclosures: [], safe_reason_code: null,
    retry_available: false, attempt_limit_reached: true })
  assert.deepEqual(scope.value.disclosures, [])
  assert.equal(scope.value.retry_available, false)
  assert.equal(scope.value.attempt_limit_reached, true)
  assert.equal(scope.finish(old, original), false)
  scope.finish(scope.begin(), { ...original, state: 'running', state_version: 9 })
  assert.equal(scope.value.state, 'succeeded')
  assert.deepEqual(scope.value.disclosures, [])
})

test('active permissions can change without a lifecycle transition', () => {
  const scope = new GenerationRequestScope()
  scope.select('trip:member')
  const run = { run_id: 'run', state: 'running', state_version: 2, cancellation_available: true }
  scope.finish(scope.begin(), run)
  scope.finish(scope.begin(), { ...run, cancellation_available: false, retry_available: false })
  assert.equal(scope.value.state, 'running')
  assert.equal(scope.value.cancellation_available, false)
})

test('late generate responses are rejected after a context change', async () => {
  const scope = new GenerationRequestScope()
  scope.select('A:member')
  const token = scope.begin('action')
  scope.select('B:member')
  const result = scope.finish(token, { run_id: 'old', state: 'succeeded', state_version: 3 })
    ? scope.value : null
  assert.equal(result, null)
  assert.equal(scope.value, null)
})
