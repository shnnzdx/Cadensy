import { useCallback, useEffect, useRef, useState } from 'react'
import { createIdempotencyKey } from './plan-feature/directEditContract.js'

const ACTIVE = new Set(['queued', 'running', 'publishing'])
export const generationIsActive = run => Boolean(run && ACTIVE.has(run.state))
export const generationPhaseText = Object.freeze({
  preparing: 'Preparing the planning run',
  researching: 'Researching places and travel facts',
  planning: 'Planning the itinerary',
  optimizing: 'Optimizing the schedule',
  checking: 'Checking the itinerary',
  refining: 'Refining the itinerary',
  finalizing: 'Finalizing the itinerary',
})

export function acceptGenerationResponse(previous, incoming) {
  if (!incoming) return previous
  if (!previous) return incoming
  if (previous.run_id !== incoming.run_id) {
    return incoming.created_at && previous.created_at && incoming.created_at < previous.created_at ? previous : incoming
  }
  if (incoming.state_version <= previous.state_version) return previous
  if (!generationIsActive(previous)) return previous
  return incoming
}

export function useGenerationRun(tripId, membershipId, requestJson, onSuccess) {
  const [run, setRun] = useState(null)
  const current = useRef(null)
  const runIdentity = useRef('')
  const retryKeys = useRef(new Map())
  const identity = useRef('')
  const sequence = useRef(0)
  const success = useRef(onSuccess)
  success.current = onSuccess
  const identityKey = (tripId && membershipId) ? tripId + ':' + membershipId : ''
  identity.current = identityKey

  const accept = useCallback((value, expected) => {
    if (identity.current !== expected) return
    const next = acceptGenerationResponse(current.current, value)
    if (next === current.current) return
    const previous = current.current
    current.current = next
    runIdentity.current = expected
    setRun(next)
    if (next?.state === 'succeeded' && previous?.state !== 'succeeded') {
      success.current?.(next)
    }
  }, [])

  const refresh = useCallback(async () => {
    if (!tripId || !membershipId) return
    const expected = tripId + ':' + membershipId
    const seq = ++sequence.current
    try {
      const result = await requestJson('/api/trips/' + encodeURIComponent(tripId) + '/generation-runs/current')
      if (seq === sequence.current) {
        if (result === null && identity.current === expected) {
          current.current = null
          setRun(null)
        } else accept(result, expected)
      }
    } catch (error) {
      if (identity.current === expected && (error?.status === 403 || error?.status === 404)) {
        current.current = null
        setRun(null)
      }
    }
  }, [tripId, membershipId, requestJson, accept])

  useEffect(() => {
    ++sequence.current
    current.current = null
    runIdentity.current = identityKey
    setRun(null)
    if (!identityKey) return
    let stopped = false
    let timer
    const tick = async () => {
      await refresh()
      if (!stopped) timer = window.setTimeout(tick, generationIsActive(current.current) ? 3000 : 15000)
    }
    tick()
    return () => { stopped = true; ++sequence.current; window.clearTimeout(timer) }
  }, [identityKey, refresh])

  const receive = useCallback(value => {
    ++sequence.current
    accept(value, identityKey)
  }, [accept, identityKey])

  const cancel = useCallback(async () => {
    if (!tripId || !current.current?.run_id) return
    const id = current.current.run_id
    const result = await requestJson('/api/trips/' + encodeURIComponent(tripId) +
      '/generation-runs/' + encodeURIComponent(id) + '/cancel', { method: 'POST' })
    receive(result)
  }, [tripId, requestJson, receive])

  const retry = useCallback(async key => {
    if (!tripId || !current.current?.run_id) return
    const id = current.current.run_id
    const retryKey = key || retryKeys.current.get(id) || createIdempotencyKey()
    retryKeys.current.set(id, retryKey)
    const result = await requestJson('/api/trips/' + encodeURIComponent(tripId) +
      '/generation-runs/' + encodeURIComponent(id) + '/retry', {
      method: 'POST', headers: { 'Idempotency-Key': retryKey },
    })
    retryKeys.current.delete(id)
    receive(result)
  }, [tripId, requestJson, receive])
  return { run: identityKey && runIdentity.current === identityKey ? run : null, refresh, receive, cancel, retry }
}
