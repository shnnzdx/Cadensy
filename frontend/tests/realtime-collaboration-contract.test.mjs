import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

import {
  createInvalidationRefreshCoalescer,
  createSseEventDecoder,
  consumeTripEventStream,
} from '../../trip/src/final/realtimeTripEvents.js'

test('SSE decoder preserves split UTF-8 payloads and emits multiple complete events', () => {
  const decoder = createSseEventDecoder()
  const encoder = new TextEncoder()
  const source = 'retry: 3000\n\nevent: ready\ndata: {"trip_id":"trip-1","scopes":["trip"],"listener_connected":true}\n\nevent: heartbeat\ndata: {"trip_id":"trip-1","label":"café"}\n\n'
  const bytes = encoder.encode(source)
  const splitAt = source.indexOf('é') + 1
  const first = bytes.slice(0, splitAt)
  const second = bytes.slice(splitAt)

  assert.deepEqual(decoder.push(first), [
    { event: 'ready', data: { trip_id: 'trip-1', scopes: ['trip'], listener_connected: true } },
  ])
  assert.deepEqual(decoder.push(second), [
    { event: 'heartbeat', data: { trip_id: 'trip-1', label: 'café' } },
  ])
  assert.equal(decoder.retryMs, 3000)
})

test('fetch-stream sends supplied session headers and forwards ready/invalidate without query credentials', async () => {
  const encoder = new TextEncoder()
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode('event: ready\ndata: {"trip_id":"trip-1","scopes":["trip"],"listener_connected":true}\n\nevent: invalidate\ndata: {"trip_id":"trip-1","scopes":["trip"]}\n\n'))
      controller.close()
    },
  })
  const calls = []
  const events = []
  const outcome = await consumeTripEventStream({
    fetchImpl: async (url, options) => {
      calls.push({ url, options })
      return new Response(stream, { status: 200 })
    },
    url: 'http://localhost:8000/api/trips/trip-1/events',
    headers: { Authorization: 'Bearer session-token', 'X-Trip-Id': 'trip-1' },
    onEvent: event => events.push(event),
  })

  assert.equal(calls[0].url.includes('?'), false)
  assert.deepEqual(calls[0].options.headers, {
    Accept: 'text/event-stream',
    Authorization: 'Bearer session-token',
    'X-Trip-Id': 'trip-1',
  })
  assert.deepEqual(events.map(event => event.event), ['ready', 'invalidate'])
  assert.equal(outcome.reason, 'eof')
  assert.equal(outcome.retryMs, 3000)
})

test('adjacent invalidations coalesce and a dirty refresh is repeated after an in-flight read', async () => {
  const resolvers = []
  let calls = 0
  const coalescer = createInvalidationRefreshCoalescer({
    refresh: () => new Promise(resolve => {
      calls += 1
      resolvers.push(resolve)
    }),
  })

  const first = coalescer.invalidate()
  await Promise.resolve()
  assert.equal(calls, 1)
  const second = coalescer.invalidate()
  resolvers.shift()()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls, 2)
  resolvers.shift()()
  await Promise.all([first, second])
  assert.equal(calls, 2)
})

test('scoped invalidations retain a second scope set received during an in-flight refresh', async () => {
  const resolvers = []
  const calls = []
  const coalescer = createInvalidationRefreshCoalescer({
    refresh: scopes => new Promise(resolve => {
      calls.push(scopes)
      resolvers.push(resolve)
    }),
  })

  const first = coalescer.invalidate(['workspace'])
  await Promise.resolve()
  assert.deepEqual(calls, [['workspace']])
  const second = coalescer.invalidate(['members'])
  resolvers.shift()()
  await Promise.resolve()
  assert.deepEqual(calls, [['workspace'], ['members']])
  resolvers.shift()()
  await Promise.all([first, second])
  assert.equal(calls.length, 2)
})

test('scoped coalescer unions simultaneous events and broad scope dominates unknown values', async () => {
  const calls = []
  const coalescer = createInvalidationRefreshCoalescer({
    refresh: async scopes => calls.push(scopes),
  })

  await Promise.all([
    coalescer.invalidate(['workspace', 'presence']),
    coalescer.invalidate(['members']),
  ])
  assert.deepEqual(calls, [['workspace', 'members', 'presence']])

  await Promise.all([
    coalescer.invalidate(['workspace']),
    coalescer.invalidate(['not-a-scope']),
  ])
  assert.deepEqual(calls[1], ['trip'])
})

test('Presence SSE invalidation routes to its independent Query instead of Workspace refresh', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')
  assert.match(source, /refresh: scopes => realtimeRefreshRef\.current\?\.\(scopes\)/)
  assert.match(source, /queryKey: presenceQueryKey/)
  const scopedRefresh = source.slice(source.indexOf('if (!broad) {'), source.indexOf('const currentPlanId = planIdRef.current'))
  assert.match(scopedRefresh, /if \(scopes\.includes\('presence'\)\)[\s\S]*invalidateQueries/)
  const presenceBranch = scopedRefresh.match(/if \(scopes\.includes\('presence'\)\) \{([\s\S]*?)\n\s*\}/)?.[1] || ''
  assert.doesNotMatch(presenceBranch, /refreshPlan\(/)
  assert.match(source, /refetchInterval: 10000/)
})

test('workspace owns one abortable fetch stream through the session-runtime identity seam', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')

  assert.match(source, /sessionRuntime\.requestIdentityFor\('trip', technicalSessionFacts\)/)
  assert.match(source, /consumeTripEventStream\(\{/)
  assert.match(source, /createInvalidationRefreshCoalescer\(/)
  assert.match(source, /new AbortController\(\)/)
  assert.match(source, /event === 'ready'/)
  assert.match(source, /event === 'invalidate'/)
  assert.match(source, /controller\?\.abort\(\)/)
  assert.doesNotMatch(source, /EventSource\s*\(/)
})

test('late Trip A refreshes do not apply Trip or current user onto Trip B', async () => {
  const source = await readFile(new URL('../../trip/src/final/TripAppState.jsx', import.meta.url), 'utf8')

  assert.match(source, /const tripFetchSeqRef = useRef\(0\)/)
  assert.match(source, /const meFetchSeqRef = useRef\(0\)/)
  assert.match(source, /tripFetchSeqRef\.current \+= 1/)
  assert.match(source, /meFetchSeqRef\.current \+= 1/)
  assert.match(source, /if \(activeTripIdRef\.current !== requestTripId \|\| seq !== tripFetchSeqRef\.current\) return null/)
  assert.match(source, /normalized\.tripId !== requestTripId/)
  assert.doesNotMatch(source, /actionsFetchSeqRef/)
  assert.doesNotMatch(source, /\/api\/trips\/\$\{requestTripId\}\/actions/)
})

test('unsaved Preferences edits survive collaborationSeq reloads of the same trip', async () => {
  const source = await readFile(new URL('../../trip/src/final/FinalApp.jsx', import.meta.url), 'utf8')

  assert.match(source, /const dirtyPrefFormRef = useRef\(false\)/)
  assert.match(source, /dirtyPrefFormRef\.current = false/)
  assert.match(source, /dirtyPrefFormRef\.current = true/)
  assert.match(source, /if \(dirtyPrefFormRef\.current\) return/)
  assert.match(source, /app\.collaborationSeq/)
})
