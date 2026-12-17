import test from 'node:test'
import assert from 'node:assert/strict'
import { isEmptyInitialWorkspace } from '../src/final/plan-feature/initialPlanningView.js'

test('membership revisions do not hide initial planning', () => {
  assert.equal(isEmptyInitialWorkspace({ initial_planning_available: true, workspace_revision: 5 }), true)
  for (const snapshot of [null, {}, { initial_planning_available: false, workspace_revision: 0 }]) {
    assert.equal(isEmptyInitialWorkspace(snapshot), false)
  }
})
