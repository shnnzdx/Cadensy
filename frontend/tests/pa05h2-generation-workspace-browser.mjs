import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

// All API data is synthetic; no provider or model requests can leave this browser.
const base = process.env.PA05H2_PREVIEW_URL || 'http://127.0.0.1:5178/trip-app/'
const output = resolve(process.env.PA05H2_SCREENSHOT_DIR || 'application_docs/tasks/pa05h2-generation-workspace-experience/screenshots')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) })
const trip = { id: 'fixture-trip', name: 'Chicago weekend', destination: 'Chicago', preferred_start_date: '2027-07-10', preferred_end_date: '2027-07-12', expected_group_size: 3, currency: 'USD', status: 'planning', member_count: 3 }
const run = (state, phase, version, fields = {}) => ({ run_id: 'fixture-run', state, phase, state_version: version, created_at: '2027-01-01T00:00:00Z', cancellation_available: ['queued', 'running'].includes(state), retry_available: ['failed','cancelled'].includes(state), ...fields })
const fixtureItems = [
  {id:'art',title:'The Art Institute of Chicago',place:'Chicago',duration_min:180,start_hour:9,day_index:1,day_date:'2027-07-10',lat:41.8796,lng:-87.6237,tags:['museum'],permissions:{can_edit:true,can_request_change:true,can_manage_booking:true,can_approve:true}},
  {id:'grant',title:'Grant Park',place:'Chicago',duration_min:45,start_hour:13,day_index:1,day_date:'2027-07-10',lat:41.8758,lng:-87.6188,tags:['park'],permissions:{can_edit:true,can_request_change:true,can_manage_booking:true,can_approve:true}},
]
const snapshot = {
  plan_id:'fixture-plan', workspace_revision:1, initial_planning_available:false,
  activity_cards:fixtureItems.map((i,n)=>({...i,position_key:String(n+1),content_version:1,card_version:1})),
  time_cards:fixtureItems.map((i,n)=>({id:'time-'+i.id,day_date:i.day_date,position_key:String(n+1),time_value:i.start_hour,card_version:1})),
  projection:fixtureItems.map((i,n)=>({activity_card_id:i.id,time_card_id:'time-'+i.id,position:n+1,day_date:i.day_date,legacy_item:i})),
  issues:[],
}
async function session(viewport, initialRun, options = {}) {
  const tripView = {...trip, cover_image_url: options.coverImageUrl || null}
  const role = options.role || 'organizer'
  let current = initialRun
  let published = options.published === true
  const context = await browser.newContext({ viewport })
  await context.addInitScript(() => {
    localStorage.setItem('tripsync:authToken', 'synthetic-fixture-token')
    localStorage.setItem('tripsync:tripId','fixture-trip')
    localStorage.setItem('tripsync:membershipId','fixture-member')
  })
  const page = await context.newPage()
  const errors = [], writes = []
  page.on('pageerror', err => errors.push(err.message))
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (url.origin === new URL(base).origin && path === '/broken-cover.png') return route.fulfill({status:404,body:''})
    if (url.origin === new URL(base).origin && path.startsWith('/images/')) return route.fulfill({path:resolve('trip/public',path.slice(1))})
    if (url.origin === new URL(base).origin && !path.startsWith('/api/')) return route.continue()
    if (url.hostname !== '127.0.0.1') return route.abort()
    const headers = {'access-control-allow-origin':'*','access-control-allow-headers':'*','access-control-allow-methods':'GET,POST,OPTIONS'}
    if (req.method() === 'OPTIONS') return route.fulfill({status:204,headers})
    let body = {}, status = 200
    if (req.method() !== 'GET') writes.push({path, method:req.method(), idempotencyKey:req.headers()['idempotency-key']})
    if (path === '/api/account') body = {id:'fixture-user',name:'Alex Morgan',email:'alex@example.test'}
    else if (path === '/api/trips') body = [{...tripView,membership_id:'fixture-member',my_role:role}]
    else if (path === '/api/me') body = {id:'fixture-user',membership_id:'fixture-member',name:'Alex Morgan',initials:'AM',role,trip_id:trip.id}
    else if (path === '/api/trips/fixture-trip') body = tripView
    else if (path.endsWith('/members')) body = {total:3,submitted:3,members:[{is_me:true,preferences_submitted:true}]}
    else if (path.endsWith('/updates')) body = []
    else if (path.endsWith('/plans/current')) {
      if (!published) { status=404; body={detail:'No plan'} }
      else body={plan_id:'fixture-plan',plan_revision:1,days:[{day_index:1,day_date:'2027-07-10'}]}
    }
    else if (path.endsWith('/workspace')) body=snapshot
    else if (path.endsWith('/comments') || path.endsWith('/changes')) body=[]
    else if (path.endsWith('/workspace-presence')) body={entries:[]}
    else if (path.endsWith('/final-plan')) body={plan_id:'fixture-plan',itinerary_revision:1,approval:{},members:[],validation:{status:'pending_approval',issues:[]}}

    else if (path.endsWith('/generation-runs/current')) { body=current; if (!current) {status=404;body={detail:'No run'}} }
    else if (path.endsWith('/plans/generate')) body=current=run('queued','preparing',1)
    else if (path.endsWith('/cancel')) body=current=run('running','researching',current.state_version+1,{cancellation_requested:true,cancellation_available:false})
    else if (path.endsWith('/retry')) body=current={...run('queued','preparing',1),run_id:'retry-run',created_at:'2027-01-02T00:00:00Z'}
    return route.fulfill({status,headers,json:body})
  })
  await page.goto(base+'#/trip/fixture-trip/plan')
  return {page,context,writes,errors,setRun:value=>{current=value},publish:()=>{published=true}}
}
const shot = (page,name) => page.screenshot({path:resolve(output,name+'.png'),fullPage:true})
try {
  if (process.argv.includes('--place-diagnostics-only')) {
    const cases = [
      ['REQUIRED_PLACE_UNRESOLVED', /review their own requested place names and lookup permissions/],
      ['REQUIRED_PLACE_NOT_SCHEDULED', /could not be included/],
    ]
    for (const [code, text] of cases) {
      const s = await session({width:390,height:844},run('blocked','checking',5,{retry_available:true,disclosures:[code,'private venue canary'],safe_reason_code:code}))
      await s.page.getByRole('heading',{name:'Planning needs your attention'}).waitFor({timeout:20000})
      await s.page.getByText(text).waitFor()
      assert.equal(await s.page.getByText('private venue canary').count(),0)
      assert.equal(await s.page.getByText(code,{exact:true}).count(),0)
      assert.equal(await s.page.getByRole('button',{name:'Retry generation'}).count(),1)
      assert.ok(await s.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      assert.deepEqual(s.errors,[])
      await s.context.close()
    }
    const member = await session({width:390,height:844},run('blocked','checking',5,{disclosures:[],safe_reason_code:'PLANNING_BLOCKED'}),{role:'participant'})
    await member.page.getByText(/Planning could not produce a verified itinerary/).waitFor({timeout:20000})
    assert.equal(await member.page.getByText(/lookup permissions/).count(),0)
    assert.equal(await member.page.getByRole('button',{name:'Retry generation'}).count(),0)
    assert.deepEqual(member.errors,[])
    await member.context.close()
    const optionalRun = run('succeeded','finalizing',5,{disclosures:['OPTIONAL_PLACE_UNRESOLVED'],published_plan_id:'fixture-plan'})
    for (const role of ['organizer','participant']) {
      const s = await session({width:1280,height:900},optionalRun,{role,published:true})
      await s.page.getByText('The Art Institute of Chicago',{exact:true}).first().waitFor({timeout:20000})
      const notice = s.page.getByText(/An optional requested place could not be verified/)
      if (role === 'organizer') await notice.waitFor({timeout:20000})
      assert.equal(await notice.count(),role==='organizer'?1:0)
      assert.equal(await s.page.locator('.generationExperience').count(),0)
      assert.deepEqual(s.errors,[])
      await s.context.close()
    }
    console.log('Named-place diagnostics, privacy-safe member view and optional-success handoff passed (mock API).')
  } else if (process.argv.includes('--before')) {
    const s=await session({width:1440,height:900},run('running','researching',1))
    await s.page.getByText('Finding places and travel information',{exact:true}).waitFor({timeout:20000})
    await shot(s.page,'01-before-1440')
    await s.context.close()
  } else {
    const s=await session({width:1440,height:900},null)
    const p=s.page
    await p.getByRole('button',{name:'Generate itinerary'}).click({timeout:20000})
    await p.getByRole('heading',{name:'Waiting to start'}).waitFor()
    assert.equal(await p.locator('.generationDestination h1').evaluate(el=>getComputedStyle(el).color),'rgb(255, 255, 255)')
    assert.equal(await p.locator('.generationDestinationImage').count(),0)
    await shot(p,'02-generation-1440')
    s.setRun(run('running','researching',2))
    await p.getByRole('heading',{name:'Finding places and travel information'}).waitFor({timeout:20000})
    await shot(p,'03-mid-generation-1440')
    s.setRun(run('running','finalizing',3))
    await p.getByRole('heading',{name:'Working on your itinerary'}).waitFor({timeout:20000})
    await p.getByRole('button',{name:'Cancel generation'}).click()
    await p.getByRole('heading',{name:'Cancelling planning'}).waitFor()
    s.setRun(run('cancelled','researching',5))
    await p.getByRole('heading',{name:'Planning cancelled'}).waitFor({timeout:20000})
    await shot(p,'04-recovery-1440')
    await p.getByRole('button',{name:'Retry generation'}).click()
    await p.getByRole('heading',{name:'Waiting to start'}).waitFor()
    assert.ok(s.writes.find(w=>w.path.endsWith('/generate'))?.idempotencyKey)
    assert.ok(s.writes.find(w=>w.path.endsWith('/retry'))?.idempotencyKey)
    const retry=(state,phase,version,fields={})=>({...run(state,phase,version,fields),run_id:'retry-run',created_at:'2027-01-02T00:00:00Z'})
    s.setRun(retry('publishing','finalizing',2,{cancellation_available:false}))
    await p.getByRole('heading',{name:'Preparing your workspace'}).waitFor({timeout:20000})
    s.setRun(retry('succeeded','finalizing',3,{cancellation_available:false}))
    await p.getByRole('button',{name:'Check workspace'}).waitFor({timeout:20000})
    assert.equal(await p.getByText('The Art Institute of Chicago',{exact:true}).count(),0)
    s.publish()
    await p.getByRole('button',{name:'Check workspace'}).click()
    await p.getByText('The Art Institute of Chicago',{exact:true}).first().waitFor({timeout:20000})
    assert.equal(await p.locator('.generationExperience').count(),0)
    assert.equal(await p.locator('[data-cw-card-type="time"]').count(),2)
    assert.equal(await p.locator('[data-cw-card-type="activity"]').count(),2)
    await shot(p,'05-workspace-1440')
    assert.deepEqual(s.errors,[])
    await s.context.close()
    const mobile=await session({width:390,height:844},run('running','planning',1),{coverImageUrl:'/broken-cover.png'})
    await mobile.page.getByRole('heading',{name:'Planning your days'}).waitFor({timeout:20000})
    await mobile.page.waitForFunction(()=>!document.querySelector('.generationDestinationImage'))
    assert.ok(await mobile.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await shot(mobile.page,'09-generation-390')
    await mobile.context.close()
    const failed=await session({width:1280,height:900},run('failed','checking',5,{retry_available:false,attempt_limit_reached:true,cancellation_available:false}))
    await failed.page.getByText('All three planning attempts have been used.',{exact:true}).waitFor({timeout:20000})
    assert.equal(await failed.page.getByRole('button',{name:'Retry generation'}).count(),0)
    await failed.context.close()
    if (process.argv.includes('--generation-only')) {
      console.log('Generation, cancellation, retry and authoritative handoff passed.')
    } else {
    const fixture=await browser.newPage({viewport:{width:1280,height:900}})
    await fixture.route('**/*',r=>new URL(r.request().url()).origin===new URL(base).origin?r.continue():r.abort())
    await fixture.goto(base+'tests/fixtures/planner-evidence.html?city=Chicago')
    await fixture.getByText('View details',{exact:true}).click()
    await shot(fixture,'06-attention-1280')
    await fixture.getByText('Activity details',{exact:true}).first().click()
    await fixture.getByText('180 min estimated',{exact:true}).last().waitFor()
    await shot(fixture,'07-activity-evidence-1280')
    await fixture.getByText('Review before final approval',{exact:true}).waitFor()
    await fixture.locator('.fixtureApproval').screenshot({path:resolve(output,'08-preapproval-1280.png')})
    await fixture.getByRole('button',{name:'View in plan'}).first().click()
    assert.equal(await fixture.locator('#art').evaluate(el=>el===document.activeElement),true)
    await fixture.getByRole('combobox',{name:'City example'}).selectOption('Paris')
    await fixture.getByText('285 min · Unscheduled time',{exact:true}).waitFor()
    await fixture.getByRole('combobox',{name:'City example'}).selectOption('Lisbon')
    await fixture.getByText('60 min · Planned break',{exact:true}).waitFor()
    await fixture.setViewportSize({width:390,height:844})
    await fixture.getByText('Activity details',{exact:true}).first().click()
    assert.ok(await fixture.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await shot(fixture,'10-evidence-390')
    await fixture.close()
    console.log('Generation, cancellation, retry, authoritative handoff and fixture UI passed.')
    }
  }
} finally { await browser.close() }
