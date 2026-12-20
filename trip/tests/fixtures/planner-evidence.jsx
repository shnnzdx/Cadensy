import React, { useState } from 'react'
import { createRoot } from 'react-dom/client'
import '../../src/final/tokens.css'
import { ActivityEvidenceDetails, PlannerRouteNote, WorkspaceAttention, PreapprovalEvidence } from '../../src/final/plan-feature/PlannerEvidence.jsx'
import './planner-evidence-fixture.css'

// Review-only snapshots derived from PA-05G.3.6 public itinerary rows.
// Times and incoming walks are from the reports; all other scenarios are
// explicitly synthetic. No model purpose, private place, or personal data.
const cities = {
  Chicago: { date: 'Sat, May 15', days: [
    { id: 'day1', name: 'Art and parks', rows: [
      ['art', '09:00', 'The Art Institute of Chicago', 'Museum', 180, null, true],
      ['grant', '13:00', 'Grant Park', 'Park', 45, 17],
      ['millennium', '15:00', 'Millennium Park', 'Park', 60, 9],
      ['crown', '17:40', 'Crown Fountain', 'Landmark', 20, 4],
    ] },
  ], budget: 'insufficient_prices', issues: [
    { category: 'price_unknown', count: 7 },
    { category: 'hours_unknown', count: 3, target: { dayId: 'day1', activityId: 'art' } },
    { category: 'budget_unverified' },
  ] },
  Lisbon: { date: 'Sat, Jun 12', days: [
    { id: 'day1', name: 'Views and gardens', rows: [
      ['view', '09:30', 'Miradouro Sophia de Mello Breyner Andresen', 'Viewpoint', 45, null],
      ['coffee', '11:00', 'Verso Coffee', 'Cafe', 45, 18],
      ['garden', '15:00', 'Jardim do Caracol da Penha', 'Garden', 45, 28],
    ] },
    { id: 'day2', name: 'An open day', rows: [['lunch', '12:30', 'O germano', 'Lunch', 90, null]] },
  ], issues: [{ category: 'price_unknown', count: 4 }, { category: 'hours_unknown', count: 2 }, { category: 'sparse_day', target: { dayId: 'day2' } }] },
  Paris: { date: 'Sat, Jul 10', days: [
    { id: 'day1', name: 'Arts and galleries', rows: [
      ['centre', '10:00', 'Centre Paris Anim’ Musidora', 'Arts centre', 60, null],
      ['gallery', '16:00', "L’aiguillage", 'Gallery', 45, 15],
      ['fab', '17:00', 'La Fab.', 'Gallery', 60, 7],
    ] },
    { id: 'day2', name: 'Art studios', rows: [
      ['ateliers', '11:00', 'Ateliers d’Artistes de Belleville', 'Gallery', 75, null],
      ['espace', '15:00', 'Espace Louise Michel', 'Arts centre', 45, 15],
      ['ellia', '17:15', 'Ellia art gallery', 'Gallery', 45, 37],
    ] },
  ], issues: [{ category: 'price_unknown', count: 6 }, { category: 'hours_unknown', count: 4 }, { category: 'gap_unexplained', target: { dayId: 'day1', activityId: 'gallery' } }] },
}
const blockerFixture = { revision: 1, status: 'blocked', issues: [
  { id: 'b1', category: 'hours_unknown', count: 2, target: { dayId: 'day1' } },
  { id: 'b2', category: 'budget_unverified' },
  { id: 'b3', category: 'overlap', target: { dayId: 'day1' } },
  { id: 'b4', category: 'route_stale', target: { dayId: 'day1' } },
] }
function Fixture() {
  const [city, setCity] = useState(new URLSearchParams(location.search).get('city') || 'Chicago')
  const [selected, setSelected] = useState('')
  const data = cities[city] || cities.Chicago
  const focus = target => {
    const id = target.activityId || target.dayId
    const el = document.getElementById(id)
    if (!el) return
    setSelected(id)
    el.focus({ preventScroll: true })
    el.scrollIntoView({ block: 'center' })
  }
  return <>
    <header className="fixtureNav"><strong>CADENSY</strong><span>Planner evidence fixture — not connected to API</span><select aria-label="City example" value={city} onChange={e => { setCity(e.target.value); setSelected('') }}>{Object.keys(cities).map(c => <option key={c}>{c}</option>)}</select></header>
    <main className="fixtureWorkspace">
      <header className="fixtureIdentity"><h1>{city}</h1><p>Itinerary review · {data.date}</p></header>
      <div className="fixtureSplit">
        <section>
          <WorkspaceAttention issues={data.issues} budget={data.budget} onFocus={focus}/>
          {data.days.map(day => <section key={day.id} id={day.id} tabIndex={-1} className={'fixtureDay ' + (selected === day.id ? 'focused' : '')}>
            <h2>{day.name}</h2>
            {day.rows.map(([id,time,title,category,minutes,walk,required]) => <React.Fragment key={id}>
              {city === 'Paris' && id === 'gallery' && <PlannerRouteNote gap={{ kind: 'unscheduled', minutes: 285 }}/>}
              {walk && <PlannerRouteNote route={{state:'verified_walking',walkingMinutes:walk}}/>}
              <div className="fixtureRow"><time>{time}</time><article tabIndex={-1} id={id} className={'fixtureActivity '+(selected===id?'focused':'')}>
                <div className="fixtureActivityName"><strong>{title}</strong><span>{category}</span></div>
                <p>{minutes} min estimated{required ? ' · Required place' : ''}</p>
                <ActivityEvidenceDetails duration={{source:'model_estimate',minutes}} price={{state:'unverified'}} openingHours="unverified" required={required}/>
              </article></div>
            </React.Fragment>)}
            {city === 'Lisbon' && day.id === 'day2' && <PlannerRouteNote gap={{kind:'intentional_break',minutes:60}}/>}
          </section>)}
        </section>
        <aside>
          <div className="fixtureMap"><p>Map placement follows the existing Workspace.</p><small>Map omitted in this offline presentation fixture.</small></div>
          <div className="fixtureApproval"><h2>Final Plan Approval</h2><p>Synthetic current-revision blocker example</p><PreapprovalEvidence validation={blockerFixture} workspaceRevision={1} onFocus={focus}/></div>
        </aside>
      </div>
    </main>
  </>
}
createRoot(document.getElementById('root')).render(<Fixture/>)
