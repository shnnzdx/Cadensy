import { classifyCardOperationError, createCardOperationAttempt } from './cardOperationContract.js'

const defer = () => {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

const copyWithVersions = (operations, versions) => operations.map(operation => {
  if (!operation.card_id || !versions.has(operation.card_id)) return operation
  return { ...operation, expected_version: versions.get(operation.card_id) }
})

const resultVersions = acknowledgement => new Map((acknowledgement?.results || [])
  .filter(result => result?.card_id && Number.isInteger(Number(result.card_version)))
  .map(result => [result.card_id, Number(result.card_version)]))

export class SemanticMutationQueue {
  constructor({ transport, onChange = () => {}, onAcknowledged = () => {} }) {
    this.transport = transport
    this.onChange = onChange
    this.onAcknowledged = onAcknowledged
    this.records = new Map()
    this.lastByResource = new Map()
    this.inflight = new Map()
  }

  snapshot() {
    return [...this.records.values()]
      .filter(record => !['confirmed', 'discarded'].includes(record.status))
      .map(({ settled, resultPromise, ...record }) => record)
  }

  publish() {
    this.onChange(this.snapshot())
  }

  submit(input, { resources = [] } = {}) {
    const touchedCardIds = [...new Set(input.operations.flatMap(operation => operation.card_id ? [operation.card_id] : []))]
    const allResources = [...new Set([...resources, ...touchedCardIds.map(id => `card:${id}`)])]
    const dependencies = [...new Set(allResources
      .map(resource => this.lastByResource.get(resource))
      .filter(id => {
        const previous = id && this.records.get(id)
        return previous && !['rejected', 'conflicted', 'confirmed', 'discarded'].includes(previous.status)
      }))]
    const attempt = createCardOperationAttempt({ ...input, dependencies })
    const settled = defer()
    const completion = defer()
    const record = {
      ...attempt,
      status: 'queued',
      resources: allResources,
      touchedCardIds,
      acknowledgement: null,
      failure: null,
      acknowledgedRevision: null,
      sent: false,
      settled,
      resultPromise: completion.promise,
      resolveResult: completion.resolve,
    }
    this.records.set(record.id, record)
    allResources.forEach(resource => this.lastByResource.set(resource, record.id))
    this.publish()
    void this.run(record.id)
    return { id: record.id, result: record.resultPromise }
  }

  async run(id) {
    const record = this.records.get(id)
    if (!record) return null
    if (this.inflight.has(id)) return this.inflight.get(id)
    if (record.status === 'acknowledged' || record.status === 'confirmed') return record
    const task = (async () => {
      if (!record.sent) {
        for (const dependencyId of record.dependencies) {
          const dependency = this.records.get(dependencyId)
          if (!dependency) continue
          const outcome = await dependency.settled.promise
          if (outcome.kind !== 'acknowledged') {
            return this.finish(record, 'conflicted', {
              kind: 'dependency_conflict',
              code: 'dependency_conflict',
              retrySameKey: false,
              message: 'An earlier edit to this card or insertion target did not save. Review the latest plan before trying again.',
            })
          }
        }
        const versions = new Map()
        for (const dependencyId of record.dependencies) {
          const dependency = this.records.get(dependencyId)
          for (const [cardId, version] of resultVersions(dependency?.acknowledgement)) versions.set(cardId, version)
        }
        if (versions.size) {
          const payload = copyWithVersions(record.payload, versions)
          record.payload = createCardOperationAttempt({
            ...record,
            operations: payload,
            idempotencyKey: record.idempotencyKey,
          }).payload
        }
        record.sent = true
      }
      record.status = 'sending'
      record.failure = null
      this.publish()
      try {
        const acknowledgement = await this.transport(record)
        record.acknowledgement = acknowledgement
        record.acknowledgedRevision = Number(acknowledgement?.workspace_revision)
        record.status = 'acknowledged'
        record.settled.resolve({ kind: 'acknowledged', acknowledgement })
        record.resolveResult({ outcome: 'acknowledged', acknowledgement })
        this.publish()
        await this.onAcknowledged(record, acknowledgement)
        return record
      } catch (error) {
        const failure = classifyCardOperationError(error)
        if (failure.kind === 'unknown') {
          record.status = 'unknown'
          record.failure = failure
          record.resolveResult({ outcome: 'unknown', failure })
          this.publish()
          return record
        }
        return this.finish(record, failure.kind === 'conflict' ? 'conflicted' : 'rejected', failure)
      }
    })().finally(() => this.inflight.delete(id))
    this.inflight.set(id, task)
    return task
  }

  finish(record, status, failure) {
    record.status = status
    record.failure = failure
    record.settled.resolve({ kind: status, failure })
    record.resolveResult({ outcome: status, failure })
    this.publish()
    return record
  }

  retrySameKey(id) {
    const record = this.records.get(id)
    if (!record || record.status !== 'unknown') return Promise.resolve(null)
    const completion = defer()
    record.resultPromise = completion.promise
    record.resolveResult = completion.resolve
    return this.run(id).then(() => record.resultPromise)
  }

  confirm(id) {
    const record = this.records.get(id)
    if (!record || record.status !== 'acknowledged') return false
    record.status = 'confirmed'
    this.publish()
    return true
  }

  discardScope({ sessionIdentity, membershipId, tripId, planId }) {
    for (const record of this.records.values()) {
      const sameScope = record.sessionIdentity === sessionIdentity
        && record.membershipId === membershipId
        && record.tripId === tripId
        && record.planId === planId
      if (sameScope || record.sent || ['acknowledged', 'unknown'].includes(record.status)) continue
      record.status = 'discarded'
      record.settled.resolve({ kind: 'discarded' })
      record.resolveResult({ outcome: 'discarded' })
    }
    this.publish()
  }
}
