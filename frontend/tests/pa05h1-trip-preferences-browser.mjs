import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { chromium } from '@playwright/test'

// Local Vite preview with synthetic API responses. No server credentials or external requests.
const base = process.env.PA05H1_PREVIEW_URL || 'http://127.0.0.1:5178/trip-app/'
const output = resolve('application_docs/tasks/pa05h1-unified-trip-preferences/screenshots')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ headless: true })
const trip = {
  id: 'fixture-trip', name: 'City weekend', destination: 'Paris',
  preferred_start_date: '2027-07-10', preferred_end_date: '2027-07-13',
  expected_group_size: 4, currency: 'EUR', status: 'planning', member_count: 2,
}

async function openPage(role, viewport, path, seed = {}) {
  let created = role !== 'new'
  let savedPreference = seed.preference || null
  let failCreate = false
  const context = await browser.newContext({ viewport })
  await context.addInitScript(({ role }) => {
    localStorage.setItem('tripsync:authToken', 'synthetic-fixture-token')
    if (role !== 'new') {
      localStorage.setItem('tripsync:tripId', 'fixture-trip')
      localStorage.setItem('tripsync:membershipId', 'fixture-member')
    }
  }, { role })
  const page = await context.newPage()
  page.setDefaultTimeout(6000)
  const writes = []
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/*', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin === new URL(base).origin) {
      if (url.pathname.startsWith('/images/')) return route.fulfill({ path: resolve('trip/public', url.pathname.slice(1)) })
      return route.continue()
    }
    if (url.hostname !== '127.0.0.1' || url.port !== '8000') return route.abort()
    const headers = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': 'GET,POST,PUT,DELETE,OPTIONS' }
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers })
    const path = url.pathname
    let body = {}
    if (request.method() !== 'GET') writes.push({ path, method: request.method(), body: request.postDataJSON() })
    if (path === '/api/account') body = { id: 'fixture-user', name: 'Alex Morgan', email: 'alex@example.test' }
    else if (path === '/api/trips' && request.method() === 'GET') body = created ? [{ ...trip, currency: undefined, expected_group_size: undefined, membership_id: 'fixture-member', my_role: role === 'new' ? 'organizer' : role }] : []
    else if (path === '/api/trips' && request.method() === 'POST') {
      if (failCreate) { failCreate = false; return route.fulfill({ status: 422, headers, json: { detail: 'Please check the trip details.' } }) }
      created = true
      body = { id: trip.id, name: trip.name, destination: trip.destination, preferred_start_date: trip.preferred_start_date, preferred_end_date: trip.preferred_end_date, status: trip.status, membership_id: 'fixture-member', member: { id: 'fixture-user', membership_id: 'fixture-member', name: 'Alex Morgan', role: 'organizer', trip_id: trip.id } }
    }
    else if (path === '/api/me') body = { id: 'fixture-user', membership_id: 'fixture-member', name: 'Alex Morgan', initials: 'AM', role: role === 'new' ? 'organizer' : role, trip_id: trip.id }
    else if (path === '/api/trips/fixture-trip') body = { ...trip, currency: undefined, expected_group_size: undefined }
    else if (path.endsWith('/preferences/me')) {
      if (request.method() === 'PUT') savedPreference = request.postDataJSON()
      body = { preference: savedPreference, constraints: seed.constraints || [] }
    }
    else if (path.endsWith('/destination-knowledge')) body = { trip_id: trip.id, trip_currency: 'EUR', destination: { canonical_name: 'Paris' }, status: 'missing' }
    else if (path.endsWith('/updates')) body = []
    else if (path.endsWith('/plans/current')) body = { id: 'fixture-plan', days: [] }
    return route.fulfill({ status: 200, headers, json: body })
  })
  await page.goto(base + '#' + path)
  return { page, context, writes, errors, failNextCreate: () => { failCreate = true } }
}

try {
  const mode = process.argv[2] || 'before'
  if (mode === 'before') {
    const { page, context } = await openPage('new', { width: 1440, height: 900 }, '/create')
    await page.getByText('Create the trip frame.').waitFor({ timeout: 20000 })
    await page.screenshot({ path: resolve(output, '01-create-before-1440.png'), fullPage: true })
    await context.close()
  } else if (mode === 'guard') {
    const session = await openPage('organizer', { width: 1440, height: 900 }, '/trip/fixture-trip/preferences')
    const { page } = session
    const budget = page.locator('#pe2-max-budget')
    const invite = page.getByRole('link', { name: 'Invite people' })
    const returnToPreferences = async () => {
      await page.getByRole('link', { name: 'Preferences', exact: true }).click()
      await page.locator('[data-hydrated="true"] #pe2-max-budget').waitFor()
    }
    let dialogs = 0
    let accept = false
    page.on('dialog', async dialog => {
      dialogs += 1
      if (accept) await dialog.accept()
      else await dialog.dismiss()
    })
    await page.locator('[data-hydrated="true"] #pe2-max-budget').waitFor()
    await invite.click()
    await page.waitForURL(url => url.hash.includes('/invite'))
    assert.equal(dialogs, 0, 'clean navigation does not prompt')
    await returnToPreferences()
    await budget.fill('321')
    await page.getByRole('button', { name: 'Culture', exact: true }).click()
    await page.getByText('Balanced', { exact: true }).click()
    await page.getByText('No, I have limited availability').click()
    await page.locator('.availabilityDays button').nth(0).click()
    await page.locator('.availabilityDays button').nth(2).click()
    await invite.click()
    assert.equal(dialogs, 1)
    assert.ok(page.url().includes('/preferences'))
    assert.equal(await budget.inputValue(), '321')
    assert.equal(await page.getByRole('button', { name: 'Culture', exact: true }).getAttribute('aria-pressed'), 'true')
    assert.equal(await page.locator('input[name="travelPace"][value="Balanced"]').isChecked(), true)
    assert.equal(await page.locator('input[name="availability"]').nth(1).isChecked(), true)
    assert.equal(await page.locator('.availabilityDays .inRange').count(), 3)
    assert.equal(session.writes.filter(x => x.path.endsWith('/preferences/me')).length, 0)
    accept = true
    await invite.click()
    await page.waitForURL(url => url.hash.includes('/invite'))
    assert.equal(dialogs, 2)
    await returnToPreferences()
    assert.equal(await budget.inputValue(), '', 'confirmed discard restores server state')
    assert.equal(await page.getByRole('button', { name: 'Culture', exact: true }).getAttribute('aria-pressed'), 'false')
    await page.getByText('I have specific requirements', { exact: true }).click()
    await page.getByRole('button', { name: /Add something that is not negotiable/ }).click()
    await page.getByRole('button', { name: /I can't walk far/ }).click()
    await page.getByPlaceholder('Optional', { exact: true }).fill('Private draft fixture')
    accept = false
    await invite.click()
    assert.equal(dialogs, 3, 'an unsaved constraint editor also prompts')
    assert.equal(await page.getByPlaceholder('Optional', { exact: true }).inputValue(), 'Private draft fixture')
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await budget.fill('456')
    await page.getByText('No additional requirements', { exact: true }).click()
    await page.getByRole('button', { name: 'Save preferences' }).click()
    await page.waitForURL(url => url.hash.includes('/plan'))
    assert.equal(dialogs, 3, 'successful save navigates without a discard prompt')
    assert.equal(session.writes.filter(x => x.path.endsWith('/preferences/me')).length, 1)
    assert.equal(session.writes.find(x => x.path.endsWith('/preferences/me')).body.maximum_budget, 456)
    assert.deepEqual(session.errors, [])
    await session.context.close()
    const editor = await openPage('organizer', { width: 1280, height: 900 }, '/trip/fixture-trip/preferences', {
      constraints: [{ id: 'fixture-constraint', kind: 'walk_limit', params: {}, importance: 'required', visibility: 'planning_only' }],
    })
    await editor.page.getByRole('button', { name: /Add something that is not negotiable/ }).click()
    await editor.page.getByRole('button', { name: /I can't walk far/ }).click()
    await editor.page.getByPlaceholder('Optional', { exact: true }).fill('Draft only')
    let editorPrompt = false
    editor.page.once('dialog', async dialog => { editorPrompt = true; await dialog.dismiss() })
    await editor.page.getByRole('link', { name: 'Invite people' }).click()
    assert.equal(editorPrompt, true, 'an open editor prompts even when the preference form is clean')
    assert.equal(await editor.page.getByPlaceholder('Optional', { exact: true }).inputValue(), 'Draft only')
    assert.equal(editor.writes.length, 0)
    assert.deepEqual(editor.errors, [])
    await editor.context.close()
    const member = await openPage('participant', { width: 1280, height: 900 }, '/trip/fixture-trip/preferences')
    await member.page.getByRole('heading', { name: 'Trip details' }).waitFor()
    assert.equal(await member.page.getByRole('link', { name: 'Invite people' }).count(), 0)
    await member.page.locator('[data-hydrated="true"] #pe2-max-budget').fill('123')
    assert.equal(await member.page.getByLabel('Trip name').count(), 0)
    await member.context.close()
    console.log('Invite guard browser regression passed')
  } else if (mode === 'after') {
    const organizer = await openPage('new', { width: 1440, height: 900 }, '/create')
    const { page } = organizer
    await page.getByRole('heading', { name: 'Create a trip' }).waitFor()
    await page.locator('.tripSetupForm').evaluate(form => { form.requestSubmit(); form.requestSubmit() })
    await page.getByText('Enter a trip name.').waitFor()
    assert.equal(organizer.writes.length, 0)
    await page.screenshot({ path: resolve(output, '06-validation-1440.png') })
    await page.getByLabel('Trip name').fill(trip.name)
    await page.getByLabel('Destination').fill(trip.destination)
    await page.getByLabel('Start date').fill(trip.preferred_start_date)
    await page.getByLabel('End date').fill(trip.preferred_end_date)
    await page.getByLabel('Expected group size').fill('4')
    await page.getByLabel('Trip currency').selectOption('EUR')
    await page.screenshot({ path: resolve(output, '02-organizer-setup-1440.png') })
    organizer.failNextCreate()
    await page.getByRole('button', { name: 'Create trip and continue' }).click()
    await page.getByRole('alert').waitFor()
    assert.equal(await page.getByLabel('Trip name').inputValue(), trip.name)
    await page.locator('.tripSetupForm').evaluate(form => { form.requestSubmit(); form.requestSubmit() })
    await page.getByRole('heading', { name: 'My preferences' }).waitFor({ timeout: 12000 }).catch(async error => {
      console.error('After creation:', page.url(), (await page.locator('body').innerText()).slice(0, 1200), organizer.errors, organizer.writes.map(x => x.path))
      throw error
    })
    await page.getByText('Trip currency', { exact: true }).waitFor()
    assert.equal(await page.locator('.tripSetupFacts div').filter({ hasText: 'Expected group size' }).locator('dd').innerText(), '4')
    assert.equal(organizer.writes.filter(x => x.path === '/api/trips').length, 2)
    assert.deepEqual(organizer.writes[1].body, {
      name: trip.name, destination: trip.destination,
      preferred_start_date: trip.preferred_start_date, preferred_end_date: trip.preferred_end_date,
      expected_group_size: 4, currency: 'EUR',
    })
    await page.getByText('Trip created. Add your preferences next.').waitFor({ state: 'hidden', timeout: 6000 })
    await page.screenshot({ path: resolve(output, '03-organizer-preferences-1440.png') })
    await page.getByText('No additional requirements', { exact: true }).click()
    await page.getByRole('button', { name: 'Save preferences' }).click()
    await page.waitForURL(url => url.hash.includes('/plan'))
    assert.equal(organizer.writes.filter(x => x.path.endsWith('/preferences/me')).length, 1)
    assert.deepEqual(organizer.errors, [])
    await organizer.context.close()

    const member = await openPage('participant', { width: 1280, height: 900 }, '/trip/fixture-trip/preferences')
    await member.page.getByRole('heading', { name: 'My preferences' }).waitFor({ timeout: 12000 }).catch(async error => {
      console.error('Member route:', member.page.url(), (await member.page.locator('body').innerText()).slice(0, 1200), member.errors)
      throw error
    })
    await member.page.getByText('EUR', { exact: true }).first().waitFor()
    assert.equal(await member.page.getByRole('link', { name: 'Invite people' }).count(), 0)
    assert.equal(await member.page.getByLabel('Trip name').count(), 0)
    await member.page.screenshot({ path: resolve(output, '04-member-details-1280.png') })
    await member.page.locator('[data-section="requirements"]').scrollIntoViewIfNeeded()
    await member.page.screenshot({ path: resolve(output, '05-member-preferences-1280.png') })
    await member.page.getByText('No additional requirements', { exact: true }).click()
    await member.page.getByRole('button', { name: 'Save preferences' }).click()
    await member.page.waitForURL(url => url.hash.includes('/plan'))
    assert.equal(member.writes.filter(x => x.path.endsWith('/preferences/me')).length, 1)
    assert.deepEqual(member.errors, [])
    await member.context.close()

    const mobile = await openPage('new', { width: 390, height: 844 }, '/create')
    await mobile.page.getByRole('heading', { name: 'Create a trip' }).waitFor()
    assert.equal(await mobile.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    await mobile.page.screenshot({ path: resolve(output, '07-create-mobile-390.png'), fullPage: true })
    await mobile.context.close()
    const mobileMember = await openPage('participant', { width: 390, height: 844 }, '/trip/fixture-trip/preferences')
    await mobileMember.page.getByRole('heading', { name: 'My preferences' }).waitFor()
    assert.equal(await mobileMember.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    await mobileMember.page.screenshot({ path: resolve(output, '08-member-preferences-mobile-390.png') })
    assert.deepEqual(mobileMember.errors, [])
    await mobileMember.context.close()
    console.log('PA-05H.1 fixture browser checks passed at 1440, 1280 and 390px')
  } else {
    throw new Error('Expected before or after')
  }
} finally {
  await browser.close()
}
