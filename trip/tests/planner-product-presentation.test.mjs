import test from 'node:test'
import assert from 'node:assert/strict'
import { generationPresentation, initialPlanningSurface } from '../src/final/plan-feature/generationPresentation.js'
import { generationPhaseText } from '../src/final/useGenerationRun.js'
import { budgetEvidence, durationEvidence, priceEvidence, hoursEvidence, routeEvidence, gapEvidence, visibleEvidenceIssues, preapprovalPresentation } from '../src/final/plan-feature/plannerEvidencePresentation.js'
test('actual phases, repeated and unknown phases never advance speculatively', () => {
  for (const [phase, text] of Object.entries(generationPhaseText)) {
    const run = {state:'running',phase}
    assert.equal(generationPresentation(run).title,text)
    assert.deepEqual(generationPresentation(run),generationPresentation(run))
  }
  assert.equal(generationPresentation({state:'queued'}).title,'Waiting to start')
  assert.equal(generationPresentation({state:'running',phase:'raw-private'}).title,'Working on your itinerary')
  assert.equal(generationPresentation({state:'running',phase:'__proto__'}).title,'Working on your itinerary')
  assert.equal(generationPresentation({state:'publishing'}).title,'Preparing your workspace')
  assert.equal(generationPresentation({state:'running',cancellation_requested:true}).title,'Cancelling planning')
  assert.equal(generationPresentation({state:'cancelled'}).busy,false)
  assert.equal(generationPresentation({state:'failed'}).busy,false)
})
test('success waits for authoritative workspace, not a date placeholder', () => {
  const base = {run:{state:'succeeded'},days:[{id:'day1'}],initialLoading:false}
  assert.equal(initialPlanningSurface({...base,snapshot:null}),true)
  assert.equal(initialPlanningSurface({...base,snapshot:{initial_planning_available:true}}),true)
  assert.equal(initialPlanningSurface({...base,snapshot:{initial_planning_available:false}}),false)
  assert.equal(initialPlanningSurface({...base,days:[],snapshot:{}}),true)
})
test('duration distinguishes user, factual, model and category estimates', () => {
  assert.equal(durationEvidence({source:'user_provided',minutes:90}).text,'90 min set by traveler')
  assert.equal(durationEvidence({source:'factual',minutes:90}).tone,'verified')
  for (const source of ['model_estimate','category_estimate']) assert.deepEqual(durationEvidence({source,minutes:90}),{text:'90 min estimated',tone:'neutral'})
  assert.equal(durationEvidence({source:'unknown',minutes:90}).text,'Duration unknown')
})
test('unknown price is not free and missing history is not a lookup', () => {
  assert.equal(priceEvidence({amount:0}).text,'Price unverified')
  assert.equal(priceEvidence({state:'verified_exact',amount:null,currency:'USD'}).text,'Price unverified')
  assert.equal(priceEvidence({state:'verified_exact',amount:0,currency:'USD'}).text,'$0.00')
  assert.equal(priceEvidence({state:'verified_range',minimum:15,maximum:20,currency:'USD'}).tone,'verified')
  assert.equal(priceEvidence({state:'estimated',amount:20,currency:'USD'}).tone,'neutral')
  assert.equal(priceEvidence({state:'checked_not_found'}).text,'Price not found')
  assert.equal(priceEvidence({state:'not_checked'}).text,'Price not checked')
  assert.equal(hoursEvidence(undefined).text,'Opening hours unverified')
  assert.equal(hoursEvidence('checked_not_found').text,'Opening hours not found')
  assert.equal(hoursEvidence('not_checked').text,'Opening hours not checked')
  assert.equal(hoursEvidence('verified_closed').tone,'attention')
})
test('route, gaps and budget communicate only explicit evidence', () => {
  assert.equal(routeEvidence({state:'verified_walking',walkingMinutes:28}).text,'28 min walk · verified')
  assert.equal(routeEvidence({state:'stale',walkingMinutes:28}).text,'Route outdated after editing')
  assert.equal(routeEvidence({walkingMinutes:28}).text,'Route unverified')
  assert.equal(gapEvidence({minutes:150}).text,'150 min · Unscheduled time')
  assert.equal(gapEvidence({kind:'planned_free_time',minutes:60}).text,'60 min · Free time')
  assert.equal(gapEvidence({kind:'intentional_break',minutes:60}).text,'60 min · Planned break')
  assert.equal(budgetEvidence('insufficient_prices').text,'Not enough price information to check budget')
})
test('approval status is not derived and stale/pending responses are unavailable', () => {
  assert.equal(preapprovalPresentation({status:'pending_approval',issues:[],revision:1},1).status,'unavailable')
  assert.equal(preapprovalPresentation({status:'passed',revision:1},1).status,'unavailable')
  assert.equal(preapprovalPresentation({status:'passed',revision:1,issues:[{category:'overlap'}]},1).status,'unavailable')
  assert.equal(preapprovalPresentation({status:'passed',issues:[],revision:1},2).status,'unavailable')
  assert.equal(preapprovalPresentation({status:'passed',issues:[],revision:1},1).status,'passed')
  assert.equal(preapprovalPresentation({status:'blocked',issues:[],revision:1},1).status,'blocked')
  assert.deepEqual(visibleEvidenceIssues([{category:'private_constraint',text:'do not expose'},{category:'overlap',id:'a',text:'raw',target:{dayId:'day1',activityId:'a'}}]),[{id:'a',text:'Activities overlap',count:null,target:{dayId:'day1',activityId:'a'}}])
})
