const DEFAULT_RETRY_MS = 3000
export const REALTIME_SCOPES = Object.freeze([
  'generation',
  'workspace',
  'members',
  'approvals',
  'comments',
  'changes',
  'change_requests',
  'updates',
  'presence',
])

export function normalizeTripInvalidationScopes(scopes) {
  if (!Array.isArray(scopes) || scopes.length === 0) return ['trip']
  if (scopes.includes('trip')) return ['trip']
  if (scopes.some(scope => !REALTIME_SCOPES.includes(scope))) return ['trip']
  return REALTIME_SCOPES.filter(scope => scopes.includes(scope))
}

export function createSseEventDecoder() {
  const textDecoder = new TextDecoder()
  let buffered = ''
  let eventName = 'message'
  let dataLines = []
  let retryMs = DEFAULT_RETRY_MS

  const dispatch = events => {
    if (!dataLines.length) {
      eventName = 'message'
      return
    }
    const text = dataLines.join('\n')
    dataLines = []
    try {
      events.push({ event: eventName, data: JSON.parse(text) })
    } catch {
      // A malformed event is never authoritative; wait for the next complete one.
    }
    eventName = 'message'
  }

  const drain = () => {
    const events = []
    while (true) {
      const lineEnd = buffered.indexOf('\n')
      if (lineEnd < 0) break
      const rawLine = buffered.slice(0, lineEnd)
      buffered = buffered.slice(lineEnd + 1)
      const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
      if (!line) {
        dispatch(events)
        continue
      }
      if (line.startsWith(':')) continue
      const separator = line.indexOf(':')
      const field = separator < 0 ? line : line.slice(0, separator)
      const value = separator < 0 ? '' : line.slice(separator + 1).replace(/^ /, '')
      if (field === 'event') eventName = value || 'message'
      if (field === 'data') dataLines.push(value)
      if (field === 'retry' && /^\d+$/.test(value)) retryMs = Number(value)
    }
    return events
  }

  return {
    get retryMs() {
      return retryMs
    },
    push(chunk) {
      buffered += textDecoder.decode(chunk, { stream: true })
      return drain()
    },
    finish() {
      buffered += textDecoder.decode()
      return drain()
    },
  }
}

export async function consumeTripEventStream({ fetchImpl = fetch, url, headers, signal, onEvent }) {
  const response = await fetchImpl(url, {
    method: 'GET',
    headers: { Accept: 'text/event-stream', ...headers },
    signal,
  })
  if (!response.ok) {
    const error = new Error(`Realtime stream request failed (${response.status})`)
    error.status = response.status
    throw error
  }
  if (!response.body?.getReader) {
    throw new Error('Realtime stream response did not include a readable body')
  }

  const decoder = createSseEventDecoder()
  const reader = response.body.getReader()
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      for (const event of decoder.push(value)) onEvent?.(event)
    }
    for (const event of decoder.finish()) onEvent?.(event)
    return { reason: 'eof', retryMs: decoder.retryMs }
  } finally {
    reader.releaseLock()
  }
}

export function createInvalidationRefreshCoalescer({ refresh }) {
  let pendingScopes = new Set()
  let running = null

  const drain = async () => {
    while (pendingScopes.size) {
      const scopes = pendingScopes.has('trip')
        ? ['trip']
        : REALTIME_SCOPES.filter(scope => pendingScopes.has(scope))
      pendingScopes = new Set()
      await refresh(scopes)
    }
  }

  const start = () => {
    if (!running) {
      running = Promise.resolve().then(drain).finally(() => {
        running = null
        if (pendingScopes.size) start()
      })
    }
    return running
  }

  return {
    invalidate(scopes = ['trip']) {
      const normalized = normalizeTripInvalidationScopes(scopes)
      if (normalized.includes('trip')) {
        pendingScopes = new Set(['trip'])
      } else if (!pendingScopes.has('trip')) {
        for (const scope of normalized) pendingScopes.add(scope)
      }
      return start()
    },
  }
}

export const tripEventsPath = tripId => `/api/trips/${encodeURIComponent(tripId)}/events`
