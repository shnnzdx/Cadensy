import test from 'node:test'
import assert from 'node:assert/strict'
import { acceptGenerationResponse, generationIsActive, generationPhaseText } from '../src/final/useGenerationRun.js'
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
