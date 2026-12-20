import { useCallback, useEffect, useRef, useState } from 'react'
import { createIdempotencyKey } from './plan-feature/directEditContract.js'

const ACTIVE = new Set(['queued', 'running', 'publishing'])
export const generationIsActive = run => Boolean(run && ACTIVE.has(run.state))
export const generationPhaseText = Object.freeze({
  preparing: 'Getting ready to plan',
  researching: 'Finding places and travel information',
  planning: 'Planning your days',
  optimizing: 'Working on your schedule',
  checking: 'Reviewing your itinerary',
  refining: 'Refining your itinerary',
  // Legacy running/finalizing can mean an attempted outcome without a draft.
  // Only the authoritative publishing state promises Workspace preparation.
  finalizing: 'Working on your itinerary',
})

export function acceptGenerationResponse(previous, incoming) {
  if (!incoming) return previous
  if (!previous) return incoming
  if (previous.run_id !== incoming.run_id) {
    return incoming.created_at && previous.created_at && incoming.created_at < previous.created_at ? previous : incoming
  }
  if (incoming.state_version < previous.state_version) return previous
  if (incoming.state_version === previous.state_version) {
    // Status authorization can change independently of the durable run version.
    // The caller has already fenced context, request sequence and run identity.
    const projection = {}
    for (const key of ['disclosures', 'safe_reason_code', 'cancellation_available',
      'retry_available', 'attempt_limit_reached']) {
      if (Object.hasOwn(incoming, key)) projection[key] = incoming[key]
    }
    return { ...previous, ...projection }
  }
  if (!generationIsActive(previous)) return previous
  return incoming
}

// Every request captures the context epoch, sequence and current run. A return
// to the same Trip creates a new epoch, so old responses remain invalid.
export class GenerationRequestScope {
  identity = ''
  epoch = 0
  sequence = 0
  pending = null
  value = null

  select(identity) {
    if (identity === this.identity) return
    this.identity = identity
    this.epoch++
    this.sequence++
    this.pending = null
    this.value = null
  }

  begin(kind = 'read') {
    if (!this.identity || this.pending) return null
    const token = { identity: this.identity, epoch: this.epoch, sequence: ++this.sequence,
      runId: this.value?.run_id, kind }
    if (kind === 'action') this.pending = token
    return token
  }

  valid(token) {
    return Boolean(token && token.identity === this.identity && token.epoch === this.epoch
      && token.sequence === this.sequence && token.runId === this.value?.run_id)
  }

  finish(token, value, error) {
    if (!this.valid(token)) return false
    if (this.pending === token) this.pending = null
    if (error) {
      if (error.status === 403 || error.status === 404) this.value = null
    } else if (value === null) {
      this.value = null
    } else if (value) {
      this.value = acceptGenerationResponse(this.value, value)
    }
    return true
  }
}

export function useGenerationRun(tripId, membershipId, requestJson, onSuccess) {
  const scope = useRef(null)
  if (!scope.current) scope.current = new GenerationRequestScope()
  const identityKey = tripId && membershipId ? tripId + ':' + membershipId : ''
  scope.current.select(identityKey)
  const [view, setView] = useState(null)
  const retryKeys = useRef(new Map())
  const success = useRef(onSuccess)
  success.current = onSuccess
  const begin = useCallback(kind => scope.current.begin(kind), [])
  const isCurrent = useCallback(token => Boolean(token && token.identity === scope.current.identity
    && token.epoch === scope.current.epoch), [])
  const receive = useCallback((token, value, error) => {
    const previous = scope.current.value
    if (!scope.current.finish(token, value, error)) return false
    const next = scope.current.value
    setView({ epoch: scope.current.epoch, value: next })
    if (next?.state === 'succeeded' && (previous?.run_id !== next.run_id || previous?.state !== 'succeeded')) {
      success.current?.(next)
    }
    return true
  }, [])

  const refresh = useCallback(async () => {
    const token = begin('read')
    if (!token) return
    try {
      const result = await requestJson('/api/trips/' + encodeURIComponent(tripId) + '/generation-runs/current')
      receive(token, result)
    } catch (error) {
      receive(token, undefined, error)
    }
  }, [tripId, requestJson, begin, receive])

  useEffect(() => {
    if (!identityKey) return
    let stopped = false
    let timer
    const tick = async () => {
      await refresh()
      if (!stopped) timer = window.setTimeout(tick, generationIsActive(scope.current.value) ? 3000 : 15000)
    }
    tick()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [identityKey, refresh])

  const action = useCallback(async (operation, suppliedKey) => {
    const id = scope.current.value?.run_id
    if (!id) return
    const token = begin('action')
    if (!token) return
    try {
      const options = { method: 'POST' }
      const retryIdentity = token.identity + ':' + id
      if (operation === 'retry') {
        const key = suppliedKey || retryKeys.current.get(retryIdentity) || createIdempotencyKey()
        retryKeys.current.set(retryIdentity, key)
        options.headers = { 'Idempotency-Key': key }
      }
      const result = await requestJson('/api/trips/' + encodeURIComponent(tripId) +
        '/generation-runs/' + encodeURIComponent(id) + '/' + operation, options)
      if (operation === 'retry') retryKeys.current.delete(retryIdentity)
      receive(token, result)
    } catch (error) {
      if (receive(token, undefined, error)) throw error
    }
  }, [tripId, requestJson, begin, receive])
  const cancel = useCallback(() => action('cancel'), [action])
  const retry = useCallback(key => action('retry', key), [action])
  return { run: view?.epoch === scope.current.epoch ? view.value : null, refresh, begin, isCurrent, receive, cancel, retry }
}
