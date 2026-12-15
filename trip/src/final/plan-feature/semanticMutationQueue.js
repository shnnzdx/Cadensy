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

const sameScope = (record, scope) => Boolean(scope)
  && record.sessionIdentity === scope.sessionIdentity
  && record.membershipId === scope.membershipId
  && record.tripId === scope.tripId
  && record.planId === scope.planId

export class SemanticMutationQueue {
  constructor({
    transport,
    beforeSend = async () => {},
    getCurrentScope = () => null,
    onChange = () => {},
    onAcknowledged = () => {},
    onRecoveryExpired = async () => {},
    now = () => Date.now(),
    retentionMs = 24 * 60 * 60 * 1000,
  }) {
    this.transport = transport
    this.beforeSend = beforeSend
    this.getCurrentScope = getCurrentScope
    this.onChange = onChange
    this.onAcknowledged = onAcknowledged
    this.onRecoveryExpired = onRecoveryExpired
    this.now = now
    this.retentionMs = retentionMs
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
    const scope = this.getCurrentScope()
    this.onChange(this.snapshot().filter(record => sameScope(record, scope)))
  }

  pruneTerminal() {
    const referenced = new Set([...this.records.values()]
      .filter(record => ['queued', 'sending', 'unknown'].includes(record.status))
      .flatMap(record => record.dependencies || []))
    for (const record of this.records.values()) {
      if (!['confirmed', 'rejected', 'conflicted', 'discarded'].includes(record.status) || referenced.has(record.id)) continue
      this.records.delete(record.id)
      for (const resource of record.resources) {
        if (this.lastByResource.get(resource) === record.id) this.lastByResource.delete(resource)
      }
    }
  }

  submit(input, { resources = [] } = {}) {
    const touchedCardIds = [...new Set(input.operations.flatMap(operation => operation.card_id ? [operation.card_id] : []))]
    const scopeKey = [input.sessionIdentity, input.membershipId, input.tripId, input.planId].join('\u001f')
    const allResources = [...new Set([...resources, ...touchedCardIds.map(id => `card:${id}`)])]
      .map(resource => `${scopeKey}\u001f${resource}`)
    const dependencies = [...new Set(allResources
      .map(resource => this.lastByResource.get(resource))
      .filter(id => {
        const previous = id && this.records.get(id)
        return previous && !['rejected', 'conflicted', 'confirmed', 'discarded', 'recovery_expired'].includes(previous.status)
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
      sentAt: null,
      baseRevision: Number.isFinite(Number(input.baseRevision)) ? Number(input.baseRevision) : null,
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
          if (record.status === 'discarded') return record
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
        record.dependencies = []
        this.pruneTerminal()
        if (record.status === 'discarded') return record
        const currentScope = this.getCurrentScope()
        if (currentScope && !sameScope(record, currentScope)) {
          return this.finish(record, 'discarded', null)
        }
        try {
          await this.beforeSend(record)
        } catch (error) {
          const failure = classifyCardOperationError(error)
          return this.finish(record, 'rejected', {
            ...failure,
            kind: error?.code === 'workspace-write-offline' ? 'offline' : failure.kind,
            retrySameKey: false,
          })
        }
        const afterPreflightScope = this.getCurrentScope()
        if (afterPreflightScope && !sameScope(record, afterPreflightScope)) return this.finish(record, 'discarded', null)
        record.sent = true
        record.sentAt = this.now()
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
    record.dependencies = []
    record.settled.resolve({ kind: status, failure })
    record.resolveResult({ outcome: status, failure })
    this.pruneTerminal()
    this.publish()
    return record
  }

  retrySameKey(id) {
    const record = this.records.get(id)
    if (!record || record.status !== 'unknown') return Promise.resolve(null)
    const currentScope = this.getCurrentScope()
    if (currentScope && !sameScope(record, currentScope)) return Promise.resolve(null)
    if (!Number.isFinite(record.sentAt) || this.now() - record.sentAt >= this.retentionMs) {
      const result = Promise.resolve(this.onRecoveryExpired(record)).then(() => {
        record.status = 'recovery_expired'
        record.failure = {
          kind: 'recovery_expired',
          retrySameKey: false,
          message: 'The safe retry window expired. The latest workspace was refreshed; review it and decide what to do next.',
        }
        record.settled.resolve({ kind: 'recovery_expired', failure: record.failure })
        this.publish()
        return { outcome: 'recovery_expired', failure: record.failure }
      })
      return result
    }
    const completion = defer()
    record.resultPromise = completion.promise
    record.resolveResult = completion.resolve
    return this.run(id).then(() => record.resultPromise)
  }

  confirm(id) {
    const record = this.records.get(id)
    if (!record || record.status !== 'acknowledged') return false
    record.status = 'confirmed'
    this.pruneTerminal()
    this.publish()
    return true
  }

  dismiss(id) {
    const record = this.records.get(id)
    if (!record || !['recovery_expired', 'rejected', 'conflicted', 'discarded', 'confirmed'].includes(record.status)) return false
    this.records.delete(id)
    for (const resource of record.resources) {
      if (this.lastByResource.get(resource) === id) this.lastByResource.delete(resource)
    }
    this.publish()
    return true
  }

  discardScope({ sessionIdentity, membershipId, tripId, planId }) {
    const scope = { sessionIdentity, membershipId, tripId, planId }
    for (const record of this.records.values()) {
      if (sameScope(record, scope) || record.sent || ['acknowledged', 'unknown'].includes(record.status)) continue
      if (['confirmed', 'rejected', 'conflicted', 'discarded', 'recovery_expired'].includes(record.status)) continue
      this.finish(record, 'discarded', null)
    }
    this.publish()
  }
}
