import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { useGenerationRun } from '../../src/final/useGenerationRun.js'
import { consumeTripEventStream } from '../../src/final/realtimeTripEvents.js'

async function requestJson(path, options) {
  const response = await fetch(path, options)
  if (!response.ok) throw Object.assign(new Error('Request failed'), { status: response.status })
  return response.json()
}

function Fixture() {
  const [trip, setTrip] = useState('trip-a')
  const [successes, setSuccesses] = useState(0)
  const generation = useGenerationRun(trip, 'member', requestJson, () => setSuccesses(n => n + 1))
  useEffect(() => {
    const controller = new AbortController()
    consumeTripEventStream({ url: '/test-events', headers: {}, signal: controller.signal,
      onEvent: ({ event, data }) => {
        if (event === 'invalidate' && data.trip_id === trip && data.scopes.includes('generation')) generation.refresh()
      } }).catch(() => null)
    return () => controller.abort()
  }, [trip, generation.refresh])
  return <main>
    <button onClick={() => setTrip('trip-b')}>Switch trip</button>
    <output id="state">{generation.run ? generation.run.run_id + ':' + generation.run.state : 'none'}</output>
    <output id="successes">{successes}</output>
  </main>
}
createRoot(document.getElementById('root')).render(<Fixture />)
