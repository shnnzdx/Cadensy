/** Client-side budget parsing and validation. Empty values are optional; explicit 0 is preserved. */

export function parseOptionalBudget(value) {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || value < 0) return null
    return value
  }
  const raw = String(value).trim()
  if (raw === '') return null
  const stripped = raw.replace(/[^0-9.-]/g, '')
  if (stripped === '' || stripped === '-' || stripped === '.') return null
  const numeric = Number(stripped)
  if (!Number.isFinite(numeric)) return null
  return numeric
}

export function preferenceBudgetError(ideal, maximum) {
  const idealBudget = parseOptionalBudget(ideal)
  const maximumBudget = parseOptionalBudget(maximum)
  if (idealBudget !== null && idealBudget < 0) return 'budget_negative'
  if (maximumBudget !== null && maximumBudget < 0) return 'budget_negative'
  if (idealBudget === null || maximumBudget === null) return null
  if (idealBudget > maximumBudget) return 'ideal_budget_exceeds_maximum'
  return null
}
