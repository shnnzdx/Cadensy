import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  bindAssistantApplyContext,
  classifyAssistantApplyResult,
  classifyConversationSuggestionPresentation,
  normalizeItemCollaboration,
  workspaceIdentityMatches,
} from '../../trip/src/final/plan-feature/a2CollaborationContract.js'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..', '..')

async function walkSourceFiles(dir) {
  const entries = await readdir(dir, { withFileTypes: true })
  const files = []
  for (const entry of entries) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      files.push(...(await walkSourceFiles(full)))
    } else if (/\.(js|jsx|mjs|ts|tsx)$/.test(entry.name)) {
      files.push(full)
    }
  }
  return files
}

const editableItem = () => normalizeItemCollaboration({
  id: 'item-1',
  title: 'Art Institute',
  settledness: 'loose',
  booked: false,
  protection: { protected: false, reason: null },
  permissions: { can_edit: true, can_approve: true, can_request_change: false, can_manage_booking: false },
})

const protectedMemberItem = (canRequestChange = true) => normalizeItemCollaboration({
  id: 'item-2',
  title: 'Millennium Park',
  settledness: 'loose',
  booked: false,
  protection: { protected: true, reason: 'majority_consensus' },
  permissions: { can_edit: false, can_approve: true, can_request_change: canRequestChange, can_manage_booking: false },
})

const protectedOrganizerItem = ({ booked = false } = {}) => normalizeItemCollaboration({
  id: 'item-3',
  title: 'Architecture Boat Tour',
  settledness: booked ? 'booked' : 'loose',
  booked,
  protection: { protected: true, reason: booked ? 'actual_booking' : 'majority_consensus' },
  permissions: { can_edit: true, can_approve: true, can_request_change: false, can_manage_booking: true },
})

test('valid direct-edit suggestion presents Ready to apply and Apply change', () => {
  const result = classifyConversationSuggestionPresentation({
    verdict: {
      path: 'notice',
      headline: 'Small adjustment',
      detail: 'Moves Art Institute to 15:00 with no conflicts.',
      checks: [],
      findings: [],
    },
    item: editableItem(),
    hasAlternatives: false,
  })

  assert.equal(result.kind, 'ready')
  assert.equal(result.status, 'Ready to apply')
  assert.equal(result.actionKind, 'apply')
  assert.equal(result.actionLabel, 'Apply change')
  assert.doesNotMatch(result.status, /group decision|round|vote/i)
})

test('schedule conflict presents Schedule conflict with review/revise action and never Apply change', () => {
  const verdict = {
    path: 'round',
    headline: 'This time already has another plan',
    detail: 'Riverwalk Dinner is already scheduled at this time. Choose an open slot instead of overlapping two activities.',
    checks: [],
    findings: [],
  }

  const withAlternatives = classifyConversationSuggestionPresentation({
    verdict: { ...verdict, reason_code: 'schedule_conflict' },
    item: editableItem(),
    hasAlternatives: true,
  })
  assert.equal(withAlternatives.kind, 'schedule_conflict')
  assert.equal(withAlternatives.status, 'Schedule conflict')
  assert.equal(withAlternatives.actionKind, 'review_alternatives')
  assert.equal(withAlternatives.actionLabel, 'Review alternatives')
  assert.notEqual(withAlternatives.actionKind, 'apply')

  const historicalFallback = classifyConversationSuggestionPresentation({
    verdict,
    item: editableItem(),
    hasAlternatives: false,
  })
  assert.equal(historicalFallback.kind, 'schedule_conflict')
  assert.equal(historicalFallback.actionKind, 'revise')
  assert.equal(historicalFallback.actionLabel, 'Revise suggestion')
  assert.doesNotMatch(historicalFallback.actionLabel, /group decision|apply/i)
})

test('missing target item and missing/unrecognized verdict never produce Ready to apply or Apply change (even for organizer)', () => {
  const missingTarget = classifyConversationSuggestionPresentation({
    verdict: { path: 'notice', reason_code: 'direct_edit', headline: 'Small adjustment', detail: 'Fits.', checks: [], findings: [] },
    item: null,
    hasAlternatives: false,
  })
  assert.equal(missingTarget.kind, 'missing_target')
  assert.equal(missingTarget.actionKind, 'revise')
  assert.notEqual(missingTarget.status, 'Ready to apply')

  const missingVerdictOrganizer = classifyConversationSuggestionPresentation({
    verdict: null,
    item: protectedOrganizerItem({ booked: false }),
    hasAlternatives: true,
  })
  assert.equal(missingVerdictOrganizer.kind, 'needs_review')
  assert.equal(missingVerdictOrganizer.actionKind, 'review_alternatives')
  assert.notEqual(missingVerdictOrganizer.actionKind, 'apply')

  const unrecognizedVerdictOrganizer = classifyConversationSuggestionPresentation({
    verdict: { path: 'round', reason_code: 'needs_review', headline: 'Review', detail: 'Needs check.', checks: [], findings: [] },
    item: protectedOrganizerItem({ booked: false }),
    hasAlternatives: false,
  })
  assert.equal(unrecognizedVerdictOrganizer.kind, 'needs_review')
  assert.equal(unrecognizedVerdictOrganizer.actionKind, 'revise')
  assert.notEqual(unrecognizedVerdictOrganizer.actionKind, 'apply')
})

test('protected item for ordinary member offers Request change (or no CTA) and never direct apply even on notice verdict', () => {
  const canRequest = classifyConversationSuggestionPresentation({
    verdict: { path: 'notice', headline: 'Small adjustment', detail: 'Fits the day.', checks: [], findings: [] },
    item: protectedMemberItem(true),
  })
  assert.equal(canRequest.kind, 'protected_member')
  assert.equal(canRequest.status, 'Protected activity')
  assert.equal(canRequest.actionKind, 'request_change')
  assert.equal(canRequest.actionLabel, 'Request change')

  const cannotRequest = classifyConversationSuggestionPresentation({
    verdict: { path: 'notice', headline: 'Small adjustment', detail: 'Fits the day.', checks: [], findings: [] },
    item: protectedMemberItem(false),
  })
  assert.equal(cannotRequest.kind, 'protected_member')
  assert.equal(cannotRequest.status, 'Protected activity')
  assert.equal(cannotRequest.actionKind, 'none')
  assert.equal(cannotRequest.actionLabel, null)
})

test('protected item for organizer preserves Organizer Protected Edit workflow and blocks booked removal', () => {
  const consensusEdit = classifyConversationSuggestionPresentation({
    verdict: { path: 'notice', headline: 'Small adjustment', detail: 'Move to 14:00.', checks: [], findings: [] },
    item: protectedOrganizerItem({ booked: false }),
    isRemoval: false,
  })
  assert.equal(consensusEdit.kind, 'protected_organizer')
  assert.equal(consensusEdit.status, 'Protected activity · Organizer edit')
  assert.equal(consensusEdit.actionKind, 'apply')
  assert.equal(consensusEdit.actionLabel, 'Apply change')
  assert.match(consensusEdit.summary, /reset|notify/i)

  const bookedRemove = classifyConversationSuggestionPresentation({
    verdict: { path: 'notice', headline: 'Remove item', detail: 'Removes activity.', checks: [], findings: [] },
    item: protectedOrganizerItem({ booked: true }),
    isRemoval: true,
  })
  assert.equal(bookedRemove.kind, 'protected_booked_remove')
  assert.equal(bookedRemove.status, 'Protected activity')
  assert.equal(bookedRemove.actionKind, 'none')
  assert.equal(bookedRemove.actionLabel, null)
})

test('hard constraint or unrecognized legacy round path renders truthful blocked/review state, never Apply change', () => {
  const hardConstraint = classifyConversationSuggestionPresentation({
    verdict: {
      path: 'confirm',
      headline: 'Budget limit exceeded',
      detail: 'This replacement pushes the trip over the required budget ceiling.',
      checks: [{ id: 'required', label: 'Budget ceiling', hit: true }],
      findings: [{ message: 'Exceeds required budget ceiling' }],
    },
    item: editableItem(),
    hasAlternatives: false,
  })
  assert.equal(hardConstraint.kind, 'constraint_blocked')
  assert.equal(hardConstraint.status, 'Blocked by trip constraint')
  assert.equal(hardConstraint.actionKind, 'revise')
  assert.equal(hardConstraint.actionLabel, 'Revise suggestion')

  const uncertainRound = classifyConversationSuggestionPresentation({
    verdict: {
      path: 'reopen_round',
      headline: 'Requires review',
      detail: 'Check this suggestion before editing.',
      checks: [],
      findings: [],
    },
    item: editableItem(),
    hasAlternatives: false,
  })
  assert.equal(uncertainRound.kind, 'needs_review')
  assert.equal(uncertainRound.status, 'Needs review')
  assert.equal(uncertainRound.actionKind, 'revise')
  assert.notEqual(uncertainRound.actionKind, 'apply')
  assert.doesNotMatch(uncertainRound.actionLabel, /group decision|round|vote/i)
})

test('stale suggestion context and revision conflict are rejected cleanly', () => {
  const captured = bindAssistantApplyContext({
    itemId: 'item-1',
    itemTitle: 'Art Institute',
    patch: { start_hour: 15 },
    itemContentVersion: 2,
    capturedPlanRevision: 4,
    tripId: 'trip-1',
    planId: 'plan-1',
    membershipId: 'mem-1',
  })
  assert.equal(captured.ok, true)
  assert.equal(
    workspaceIdentityMatches(captured, { tripId: 'trip-1', planId: 'plan-1', membershipId: 'mem-1' }),
    true,
  )
  assert.equal(
    workspaceIdentityMatches(captured, { tripId: 'trip-2', planId: 'plan-1', membershipId: 'mem-1' }),
    false,
  )

  const unbound = bindAssistantApplyContext({
    itemId: 'item-1',
    patch: { start_hour: 15 },
    tripId: 'trip-1',
    planId: 'plan-1',
    membershipId: 'mem-1',
  })
  assert.equal(unbound.ok, false)
  assert.equal(unbound.reason, 'unbound')

  const staleOutcome = classifyAssistantApplyResult({
    outcome: 'rejected',
    failure: { code: 'revision_mismatch', message: 'Plan was updated by another member.' },
  })
  assert.equal(staleOutcome.kind, 'rejected')
  assert.match(staleOutcome.message, /updated by another member/i)

  const discardedOutcome = classifyAssistantApplyResult({
    outcome: 'discarded',
    ignored: true,
  })
  assert.equal(discardedOutcome.kind, 'discarded')
})

test('active trip/src and frontend/app contain no retired legacy API routes or obsolete group-decision CTA copy', async () => {
  const scanRoots = [
    path.join(REPO_ROOT, 'trip', 'src'),
    path.join(REPO_ROOT, 'frontend', 'app'),
  ]
  const forbiddenPatterns = [
    { name: 'retired /rounds route', regex: /\/api\/(?:trips\/[^/'"]+\/)?rounds\b/ },
    { name: 'retired /proposals route', regex: /\/api\/(?:trips\/[^/'"]+\/)?proposals\b/ },
    { name: 'retired /actions route', regex: /\/api\/trips\/[^/'"]+\/actions\b/ },
    { name: 'retired /objections route', regex: /\/objections\b/ },
    { name: 'retired /classify route', regex: /\/api\/plans\/[^/'"]+\/classify\b/ },
    { name: 'obsolete Start group decision CTA', regex: /Start group decision/ },
    { name: 'obsolete GROUP DECISION label', regex: /\bGROUP DECISION\b/ },
  ]

  for (const root of scanRoots) {
    const files = await walkSourceFiles(root)
    for (const file of files) {
      const content = await readFile(file, 'utf8')
      const rel = path.relative(REPO_ROOT, file)
      for (const { name, regex } of forbiddenPatterns) {
        assert.doesNotMatch(content, regex, `${rel} must not contain ${name}`)
      }
    }
  }
})
