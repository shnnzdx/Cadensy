import assert from 'node:assert/strict'
import test from 'node:test'
import { emptyTripSetup, validateTripSetup, tripSetupPayload, tripCreationMayHaveSucceeded } from '../src/final/tripSetupContract.js'

const valid = {
  ...emptyTripSetup(), name: ' Paris weekend ', destination: ' Paris ',
  start: '2027-07-10', end: '2027-07-13', groupSize: '4', currency: 'EUR',
}

test('setup sends only supported normalized trip fields', () => {
  assert.deepEqual(validateTripSetup(valid), {})
  assert.deepEqual(tripSetupPayload(valid), {
    name: 'Paris weekend', destination: 'Paris', preferred_start_date: '2027-07-10',
    preferred_end_date: '2027-07-13', expected_group_size: 4, currency: 'EUR',
  })
})

test('invalid dates, sizes and currencies cannot be submitted', () => {
  for (const [field, value] of [
    ['name', '  '], ['destination', ''], ['start', '2027-02-30'],
    ['end', '2027-07-09'], ['groupSize', '0'], ['groupSize', '1.5'],
    ['groupSize', '9007199254740992'], ['currency', 'INVALID'],
  ]) {
    const form = { ...valid, [field]: value }
    assert.ok(validateTripSetup(form)[field])
    assert.throws(() => tripSetupPayload(form))
  }
  assert.deepEqual(validateTripSetup({ ...valid, end: valid.start }), {})
})

test('ambiguous creation failures require checking My Trips before another attempt', () => {
  assert.equal(tripCreationMayHaveSucceeded(new TypeError('Network error')), true)
  assert.equal(tripCreationMayHaveSucceeded({ status: 503 }), true)
  assert.equal(tripCreationMayHaveSucceeded({ status: 408 }), true)
  assert.equal(tripCreationMayHaveSucceeded({ status: 422 }), false)
})
