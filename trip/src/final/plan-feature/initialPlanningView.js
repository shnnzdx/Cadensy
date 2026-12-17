// Date and membership revisions can exist before the first publication.
export function isEmptyInitialWorkspace(snapshot) {
  return snapshot?.initial_planning_available === true
}
