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

test('scope changes discard unsent operations and keep sent unknown recovery isolated', async () => {
  let releaseUnknown
  const gate = new Promise(resolve => { releaseUnknown = resolve })
  const sent = []
  const published = []
  const current = { sessionIdentity: 'account:member-1', membershipId: 'member-1', tripId: 'trip-1', planId: 'plan-1' }
  const queue = new SemanticMutationQueue({
    transport: async record => {
      sent.push(record.idempotencyKey)
      if (record.idempotencyKey === 'unknown-old-scope') {
        await gate
        throw new TypeError('response lost')
      }
      return { workspace_revision: 2, results: [] }
    },
    getCurrentScope: () => current,
    onChange: records => published.push(records.map(record => record.idempotencyKey)),
  })
  const unknown = queue.submit(attempt('unknown-old-scope', 'card-a', 1, 10))
  await tick()
  current.tripId = 'trip-2'
  current.planId = 'plan-2'
  published.length = 0
  queue.discardScope(current)
  const otherWorkspace = queue.submit({ ...attempt('current-scope-same-date', 'card-a', 1, 12), tripId: 'trip-2', planId: 'plan-2' })
  assert.equal((await otherWorkspace.result).outcome, 'acknowledged', 'a reused lane/card resource name in another workspace has no dependency on the old scope')
  const unsent = queue.submit({ ...attempt('queued-old-scope', 'card-a', 1, 11), tripId: 'trip-1' })
  queue.discardScope(current)
  assert.equal((await unsent.result).outcome, 'discarded')
  releaseUnknown()
  assert.equal((await unknown.result).outcome, 'unknown')
  assert.deepEqual(sent, ['unknown-old-scope', 'current-scope-same-date'])
  assert.equal(queue.snapshot().find(record => record.id === 'unknown-old-scope').status, 'unknown')
  assert.ok(published.every(ids => ids.every(id => id !== 'unknown-old-scope')), 'old-scope records are not published into the current workspace')
})

test('disconnect while waiting for a dependency rejects an unsent request without same-key recovery', async () => {
  let online = true
  let releaseFirst
  const firstGate = new Promise(resolve => { releaseFirst = resolve })
  const sent = []
  const queue = new SemanticMutationQueue({
    beforeSend: () => {
      if (!online) throw Object.assign(new Error('offline'), { code: 'workspace-write-offline' })
    },
    transport: async record => {
      sent.push(record.idempotencyKey)
      if (record.idempotencyKey === 'prior-op') await firstGate
      return { workspace_revision: 2, results: [{ card_id: 'card-a', card_version: 2 }] }
    },
  })
  const first = queue.submit(attempt('prior-op', 'card-a', 1, 10))
  const dependent = queue.submit(attempt('dependent-offline', 'card-a', 1, 11))
  await tick()
  online = false
  releaseFirst()
  await first.result
  assert.equal((await dependent.result).outcome, 'rejected')
  assert.deepEqual(sent, ['prior-op'])
  assert.equal(queue.records.has('dependent-offline'), false, 'a resolved unsent rejection is removed from the queue')
  assert.equal(await queue.retrySameKey('dependent-offline'), null)
})

test('unknown retries stop after the 24-hour server retention window and refresh authority', async () => {
  let now = 1000
  let refreshes = 0
  let sends = 0
  const queue = new SemanticMutationQueue({
    now: () => now,
    retentionMs: 24 * 60 * 60 * 1000,
    transport: async () => {
      sends += 1
      throw new TypeError('response lost')
    },
    onRecoveryExpired: async () => { refreshes += 1 },
  })
  const created = queue.submit(attempt('expired-unknown', 'card-a', 1, 10))
  assert.equal((await created.result).outcome, 'unknown')
  now += 24 * 60 * 60 * 1000 + 1
  const result = await queue.retrySameKey('expired-unknown')
  assert.equal(result.outcome, 'recovery_expired')
  assert.equal(sends, 1)
  assert.equal(refreshes, 1)
})
