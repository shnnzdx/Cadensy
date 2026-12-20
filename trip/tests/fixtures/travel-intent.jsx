import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import '../../src/final/tokens.css'
import '../../src/final/final.css'
import '../../src/final/product-unification.css'
import { RequestedPlacesSection, PlannedWalkingField } from '../../src/final/TravelIntentFields.jsx'
import { EMPTY_PLACE_DRAFT } from '../../src/final/travelIntentPresentation.js'

function Fixture() {
  const params = new URLSearchParams(location.search)
  const city = params.get('city') || 'Chicago'
  const [places, setPlaces] = useState([])
  const [draft, setDraft] = useState({ ...EMPTY_PLACE_DRAFT })
  const [walking, setWalking] = useState(city === 'Chicago' ? '3' : '')
  const [confirmed, setConfirmed] = useState(false)
  const interests = city === 'Chicago' ? ['Architecture', 'History', 'Museums']
    : city === 'Lisbon' ? ['Local culture', 'Food and cafes', 'Scenic viewpoints', 'Neighborhoods']
      : params.get('role') === 'member' ? ['Neighborhoods', 'Photography', 'Cafes and food'] : ['Art', 'Museums', 'Architecture']
  return <main className="preferenceWrap editorialForm pe2Wrap" style={{ margin: '32px auto', maxWidth: 960, width: 'calc(100% - 32px)' }}>
    <div className="pageHeading"><div><span className="eyebrow">{city} · Component review only</span><h1>My preferences</h1><p>Synthetic fixture — no API or saved data.</p></div></div>
    <section className="preferenceCard preferenceFlow pe2Flow">
      <div className="pe2Section"><h2>What do you enjoy?</h2><div className="pe2SelectedBar">
        {interests.map(name => <span key={name} className="pe2SelectedPill">{name}</span>)}
      </div></div>
      <RequestedPlacesSection places={places} draft={draft} onChange={setPlaces} onDraftChange={setDraft}/>
      {city === 'Chicago' && <div className="pe2Section"><h2>Additional requirements</h2>
        <PlannedWalkingField value={walking} onChange={setWalking} requiresReconfirmation={params.has('legacy')} confirmed={confirmed} onConfirm={setConfirmed}/>
        <label>How strict is this? <select aria-label="How strict is this?"><option>Not negotiable</option><option>Prefer, but flexible</option></select></label>
        <label>Who can see this? <select aria-label="Who can see this?"><option>Only Cadensy</option><option>Whole group</option></select></label>
      </div>}
      {city === 'Lisbon' && <div className="pe2Section"><h2>Your travel pace</h2><p>Relaxed</p></div>}
      {city === 'Paris' && <div className="pe2Section"><h2>Your travel budget</h2><label>Ideal budget <input type="number" defaultValue="200"/></label><label>Maximum budget <input type="number" placeholder="Optional hard ceiling"/></label></div>}
      {params.has('review') && <div className="formFooter"><button type="button" className="btn btnSecondary" onClick={() => setPlaces(current => current.map((place, i) => ({ ...place, resolution: i === 0 ? 'notFound' : 'submitted' })))}>Show controlled unresolved response</button></div>}
    </section>
  </main>
}
createRoot(document.getElementById('root')).render(<Fixture/>)
