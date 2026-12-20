import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { chromium } from '@playwright/test'

// Isolated component review; no API, persistence, or provider simulation.
const base = process.env.PA05H32_PREVIEW_URL || 'http://127.0.0.1:5178/trip-app/'
const output = resolve('application_docs/tasks/pa05h3-2-travel-intent/screenshots')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {}),
})
const errors = []
async function open(city, width, extra = '') {
  const context = await browser.newContext({ viewport: { width, height: 900 } })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/*', route => new URL(route.request().url()).origin === new URL(base).origin ? route.continue() : route.abort())
  await page.goto(base + 'tests/fixtures/travel-intent.html?city=' + city + extra)
  await page.getByRole('heading', { name: 'Places you want to visit' }).waitFor()
  return { context, page }
}
async function noOverflow(page) {
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'page horizontal overflow')
}
async function add(page, name, intent = 'preferred') {
  await page.getByLabel('Place name').fill(name)
  await page.getByLabel('Visit priority').selectOption(intent)
  await page.getByLabel('Place name').press('Enter')
}
try {
  for (const width of [1440, 1280, 390]) {
    const { page, context } = await open('Chicago', width, '&review&legacy')
    await add(page, 'The Art Institute of Chicago', 'required')
    await add(page, 'Chicago Architecture Center', 'required')
    assert.equal(await page.locator('.travelIntentMust').count(), 2)
    await add(page, ' chicago   architecture center ')
    await page.getByRole('alert').getByText(/already on your list/).waitFor()
    assert.equal(await page.locator('.travelIntentRow').count(), 2)
    await page.getByLabel('Place name').press('Escape')
    await page.getByRole('button', { name: 'Edit Chicago Architecture Center' }).click()
    assert.equal(await page.getByLabel('Place name').inputValue(), 'Chicago Architecture Center')
    await page.getByLabel('Visit priority').selectOption('preferred')
    await page.getByRole('button', { name: 'Update place' }).click()
    assert.equal(await page.locator('.travelIntentMust').count(), 1)
    await page.getByRole('button', { name: 'Edit Chicago Architecture Center' }).click()
    await page.getByLabel('Visit priority').selectOption('required')
    await page.getByRole('button', { name: 'Update place' }).click()
    await page.getByRole('button', { name: 'Show controlled unresolved response' }).click()
    await page.getByText(/Check the name or add the city so this required stop/).waitFor()
    await page.getByLabel('Maximum planned walking per day').fill('2.5')
    await page.getByRole('checkbox', { name: /previous requirement/ }).check()
    assert.equal(await page.getByLabel('Maximum planned walking per day').inputValue(), '2.5')
    assert.equal(await page.getByRole('checkbox', { name: /previous requirement/ }).isChecked(), true)
    await noOverflow(page)
    await page.screenshot({ path: resolve(output, 'chicago-' + width + '.png'), fullPage: true })
    const longName = 'Long named venue ' + 'with multiple alternative official names '.repeat(3)
    await add(page, longName)
    await noOverflow(page)
    await page.getByRole('button', { name: 'Remove ' + longName.trim() }).click()
    assert.equal(await page.locator('.travelIntentRow').count(), 2)
    await context.close()
  }
  const lisbon = await open('Lisbon', 1280)
  assert.equal(await lisbon.page.locator('.travelIntentRow').count(), 0)
  await lisbon.page.getByText('Relaxed', { exact: true }).waitFor()
  await lisbon.page.screenshot({ path: resolve(output, 'lisbon-empty-1280.png'), fullPage: true })
  await noOverflow(lisbon.page)
  await lisbon.context.close()
  for (const role of ['organizer', 'member']) {
    const paris = await open('Paris', 390, '&role=' + role)
    assert.equal(await paris.page.getByLabel('Ideal budget').inputValue(), '200')
    assert.equal(await paris.page.getByLabel('Maximum budget').inputValue(), '')
    assert.equal(await paris.page.locator('.travelIntentRow').count(), 0)
    await noOverflow(paris.page)
    await paris.page.screenshot({ path: resolve(output, 'paris-' + role + '-390.png'), fullPage: true })
    await paris.context.close()
  }
  assert.deepEqual(errors, [])
  console.log('PASS — isolated Chicago (1440/1280/390), Lisbon empty, Paris role fixtures, no page errors or horizontal overflow.')
} finally {
  await browser.close()
}
