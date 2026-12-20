import { SUPPORTED_BUDGET_CURRENCIES } from './preferenceContract.js'

export const emptyTripSetup = () => ({
  name: '', destination: '', start: '', end: '', groupSize: '', currency: 'USD',
})

const validDate = value => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false
  const date = new Date(value + 'T00:00:00Z')
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function validateTripSetup(form) {
  const errors = {}
  if (!form.name.trim()) errors.name = 'Enter a trip name.'
  if (!form.destination.trim()) errors.destination = 'Enter a destination.'
  if (!validDate(form.start)) errors.start = 'Choose a start date.'
  if (!validDate(form.end)) errors.end = 'Choose an end date.'
  else if (validDate(form.start) && form.end < form.start) errors.end = 'End date must be on or after the start date.'
  if (!/^\d+$/.test(String(form.groupSize)) || !Number.isSafeInteger(Number(form.groupSize)) || Number(form.groupSize) < 1) {
    errors.groupSize = 'Enter a whole number of at least 1.'
  }
  if (!SUPPORTED_BUDGET_CURRENCIES.includes(form.currency)) errors.currency = 'Choose a supported currency.'
  return errors
}

export function tripSetupPayload(form) {
  if (Object.keys(validateTripSetup(form)).length) throw new Error('Invalid trip setup')
  return {
    name: form.name.trim(),
    destination: form.destination.trim(),
    preferred_start_date: form.start,
    preferred_end_date: form.end,
    expected_group_size: Number(form.groupSize),
    currency: form.currency,
  }
}

// A failed response after dispatch may still have created the trip.
export function tripCreationMayHaveSucceeded(error) {
  return !Number.isInteger(error?.status) || error.status >= 500 || error.status === 408
}
