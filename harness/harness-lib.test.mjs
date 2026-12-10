import assert from 'node:assert/strict'
import test from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadFeatureMap, validateFeatureMap } from './harness-lib.mjs'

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
