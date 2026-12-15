import test from 'node:test'
import assert from 'node:assert/strict'
import { SemanticMutationQueue } from '../src/final/plan-feature/semanticMutationQueue.js'

const attempt = (key, cardId, expectedVersion, timeValue) => ({
  idempotencyKey: key,
  operations: [{
    action: 'update_time_card',
    card_id: cardId,
    expected_version: expectedVersion,
    patch: { time_value: timeValue },
  }],
  sessionIdentity: 'account:member-1',
  membershipId: 'member-1',
  tripId: 'trip-1',
  planId: 'plan-1',
})

const tick = () => new Promise(resolve => setImmediate(resolve))

test('serializes same-card intent and advances version only from its own acknowledged predecessor', async () => {
  let releaseFirst
  const firstGate = new Promise(resolve => { releaseFirst = resolve })
  const sent = []
  const queue = new SemanticMutationQueue({
    transport: async record => {
      sent.push({ id: record.idempotencyKey, payload: record.payload })
      if (record.idempotencyKey === 'first-op') await firstGate
      const nextVersion = record.payload[0].expected_version + 1
      return {
        workspace_revision: nextVersion,
        results: [{ card_id: 'time-card-1', card_version: nextVersion }],
      }
    },
  })

  const first = queue.submit(attempt('first-op', 'time-card-1', 7, 10))
  const second = queue.submit(attempt('second-op', 'time-card-1', 7, 11))
  await tick()
  assert.equal(sent.length, 1)
  releaseFirst()
  assert.equal((await first.result).outcome, 'acknowledged')
  assert.equal((await second.result).outcome, 'acknowledged')
  assert.equal(sent[0].payload[0].expected_version, 7)
  assert.equal(sent[1].id, 'second-op')
  assert.equal(sent[1].payload[0].expected_version, 8)
})

test('different card writes progress independently', async () => {
  let releaseFirst
  const firstGate = new Promise(resolve => { releaseFirst = resolve })
  const sent = []
  const queue = new SemanticMutationQueue({
    transport: async record => {
      sent.push(record.idempotencyKey)
      if (record.idempotencyKey === 'slow-card') await firstGate
      return { workspace_revision: 4, results: [{ card_id: record.payload[0].card_id, card_version: 2 }] }
    },
  })
  const first = queue.submit(attempt('slow-card', 'time-card-a', 1, 10))
  const second = queue.submit(attempt('other-card', 'time-card-b', 1, 10))
  await tick()
  assert.deepEqual(sent, ['slow-card', 'other-card'])
  releaseFirst()
  await Promise.all([first.result, second.result])
})

test('unknown outcome blocks dependents until the same key is explicitly retried', async () => {
  const sent = []
  const queue = new SemanticMutationQueue({
    transport: async record => {
      sent.push({ id: record.idempotencyKey, payload: record.payload })
      if (record.idempotencyKey === 'unknown-op' && sent.filter(entry => entry.id === 'unknown-op').length === 1) {
        throw new TypeError('response lost')
      }
      return { workspace_revision: 5, results: [{ card_id: 'time-card-1', card_version: 9 }] }
    },
  })
  const first = queue.submit(attempt('unknown-op', 'time-card-1', 8, 10))
  const second = queue.submit(attempt('dependent-op', 'time-card-1', 8, 11))
  assert.equal((await first.result).outcome, 'unknown')
  await tick()
  assert.deepEqual(sent.map(entry => entry.id), ['unknown-op'])

  assert.equal((await queue.retrySameKey('unknown-op')).outcome, 'acknowledged')
  assert.equal((await second.result).outcome, 'acknowledged')
  assert.deepEqual(sent.map(entry => entry.id), ['unknown-op', 'unknown-op', 'dependent-op'])
  assert.equal(sent[1].payload, sent[0].payload)
  assert.equal(sent[2].payload[0].expected_version, 9)
})

test('a rejected predecessor prevents a dependent operation from being sent', async () => {
  const sent = []
  const queue = new SemanticMutationQueue({
    transport: async record => {
      sent.push(record.idempotencyKey)
      if (record.idempotencyKey === 'bad-op') {
        throw Object.assign(new Error('protected'), {
          status: 409,
          body: { detail: { code: 'protected_item', message: 'protected' } },
        })
      }
      return { workspace_revision: 5, results: [] }
    },
  })
  const first = queue.submit(attempt('bad-op', 'time-card-1', 1, 10))
  const second = queue.submit(attempt('dependent-op', 'time-card-1', 1, 11))
  assert.equal((await first.result).outcome, 'rejected')
  assert.equal((await second.result).outcome, 'conflicted')
  assert.deepEqual(sent, ['bad-op'])
})
