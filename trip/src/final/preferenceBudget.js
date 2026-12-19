/** Client-side budget parsing and validation (FE-01).
 *
 * Strictly distinguishes:
 * - blank (empty / null / undefined) -> optional unset
 * - zero (0, "0", "0.00", "$0") -> explicit 0
 * - valid decimal amount -> exact numeric value preserving decimal precision
 * - invalid input (garbage text, multiple dots, malformed commas, negative) -> blocked
 */

const LEADING_CURRENCY_PREFIX_RE = /^(?:(?:CA|US|HK|NZ|AU)?\$|€|£|¥|CN¥|RMB|USD|CAD|CNY|EUR|GBP|JPY)\s*/i
const STRICT_NUMBER_RE = /^[+-]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)$/

export function parseBudgetInput(value) {
  if (value === null || value === undefined) {
    return { status: 'blank', value: null, error: null }
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      return { status: 'invalid', value: null, error: 'budget_invalid' }
    }
    if (value < 0) {
      return { status: 'invalid', value: null, error: 'budget_negative' }
    }
    return { status: 'valid', value, error: null }
  }
  const trimmed = String(value).trim()
  if (trimmed === '') {
    return { status: 'blank', value: null, error: null }
  }
  // Allow an optional leading currency symbol/code (e.g. "$500", "€125.50", "CA$1,200").
  const withoutSymbol = trimmed.replace(LEADING_CURRENCY_PREFIX_RE, '').trim()
  if (withoutSymbol === '' || !STRICT_NUMBER_RE.test(withoutSymbol)) {
    return { status: 'invalid', value: null, error: 'budget_invalid' }
  }
  const normalized = withoutSymbol.replace(/,/g, '')
  const numeric = Number(normalized)
  if (!Number.isFinite(numeric)) {
    return { status: 'invalid', value: null, error: 'budget_invalid' }
  }
  if (numeric < 0) {
    return { status: 'invalid', value: null, error: 'budget_negative' }
  }
  return { status: 'valid', value: numeric, error: null }
}

export function parseOptionalBudget(value) {
  const parsed = parseBudgetInput(value)
  return parsed.status === 'valid' ? parsed.value : null
}

export function preferenceBudgetError(ideal, maximum) {
  const idealParsed = parseBudgetInput(ideal)
  if (idealParsed.status === 'invalid') return idealParsed.error
  const maxParsed = parseBudgetInput(maximum)
  if (maxParsed.status === 'invalid') return maxParsed.error
  if (idealParsed.status !== 'valid' || maxParsed.status !== 'valid') return null
  if (idealParsed.value > maxParsed.value) return 'ideal_budget_exceeds_maximum'
  return null
}

export function budgetErrorMessage(code) {
  if (code === 'budget_invalid') {
    return 'Enter a valid non-negative budget amount (for example 450 or 125.50), or leave it blank.'
  }
  if (code === 'budget_negative') {
    return 'Budget amounts must be 0 or greater.'
  }
  if (code === 'ideal_budget_exceeds_maximum') {
    return 'Ideal budget must be less than or equal to the maximum budget.'
  }
  return ''
}
