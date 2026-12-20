import { durationEvidence, priceEvidence, hoursEvidence, routeEvidence, budgetEvidence, gapEvidence, visibleEvidenceIssues, preapprovalPresentation } from './plannerEvidencePresentation.js'
import './planner-evidence.css'

function EvidenceReading({ value }) {
  return <span className={'evidenceReading ' + value.tone}>{value.text}</span>
}

export function ActivityEvidenceDetails({ duration, price, openingHours, required, protectedCommitment, embedded = false }) {
  const content = <dl>
      <dt>Duration</dt><dd><EvidenceReading value={durationEvidence(duration)}/></dd>
      <dt>Admission</dt><dd><EvidenceReading value={priceEvidence(price)}/></dd>
      <dt>Opening hours</dt><dd><EvidenceReading value={hoursEvidence(openingHours)}/></dd>
      {(required || protectedCommitment) && <><dt>Commitment</dt><dd>{protectedCommitment ? 'Protected commitment' : 'Required place'}</dd></>}
    </dl>
  return embedded ? <div className="plannerEvidenceDetails">{content}</div>
    : <details className="plannerEvidenceDetails"><summary>Activity details</summary>{content}</details>
}
export function PlannerRouteNote({ route, gap }) {
  return <p className="plannerRouteNote"><EvidenceReading value={gap ? gapEvidence(gap) : routeEvidence(route)}/></p>
}
function IssueList({ issues, onFocus }) {
  return <ul className="plannerEvidenceIssues">{issues.map((issue, i) => <li key={issue.id || i}>
    <span>{issue.text}{issue.count ? ` (${issue.count})` : ''}</span>
    {issue.target && onFocus && <button type="button" className="evidenceFocus" onClick={() => onFocus(issue.target)}>View in plan</button>}
  </li>)}</ul>
}
export function WorkspaceAttention({ issues, budget, planning, onFocus }) {
  const visible = visibleEvidenceIssues(issues)
  if (!visible.length && budget == null && !planning) return null
  return <section className="plannerAttention">
    <div className="plannerAttentionHeading">
      <div><h3>Your itinerary is ready to explore</h3><p>{planning?.planner_outcome === 'incomplete' || planning?.admission === 'provisional'
        ? 'Some information remains unverified. You can continue editing your itinerary.'
        : 'Review available planning evidence as you edit.'}</p></div>
    </div>
    <details className="plannerEvidenceDetails">
      <summary>Planning evidence and review items</summary>
        {budget != null && <p>Initial planner finding · <EvidenceReading value={budgetEvidence(budget)}/></p>}
      <IssueList issues={visible} onFocus={onFocus}/>
    </details>
  </section>
}
export function PreapprovalEvidence({ validation, workspaceRevision, onFocus }) {
  const view = preapprovalPresentation(validation, workspaceRevision)
  return <section className="plannerPreapproval">
    <h3>{view.title}</h3>
    <p>{view.description}</p>
    {view.issues.length > 0 && <IssueList issues={view.issues} onFocus={onFocus}/>}
  </section>
}
