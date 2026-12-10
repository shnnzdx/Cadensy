const DEFAULT_RETRY_MS = 3000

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
  let dirty = false
  let running = null

  const drain = async () => {
    do {
      dirty = false
      await refresh()
    } while (dirty)
  }

  return {
    invalidate() {
      dirty = true
      if (!running) {
        running = drain().finally(() => {
          running = null
        })
      }
      return running
    },
  }
}

export const tripEventsPath = tripId => `/api/trips/${encodeURIComponent(tripId)}/events`
