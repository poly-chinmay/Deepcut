// The browser's half of test_early.py, from the form to the first feed: node early.e2e.js <origin> <folder with the codes>. The server has two early places.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }
const { chromium } = playwright, [URL, folder] = process.argv.slice(2)
const code = email => { const file = path.join(folder, email), text = fs.readFileSync(file, 'utf8'); fs.rmSync(file); return text }
;(async () => {
  const browser = await chromium.launch(), errors = []
  const visit = async (options, hash = '') => {
    const page = await (await browser.newContext({ ignoreHTTPSErrors: true, ...options })).newPage()
    page.on('pageerror', e => errors.push(e.message)); page.on('console', m => { if (m.type() === 'error' && !/ERR_|ytimg|status of 4/.test(m.text())) errors.push(m.text()) })
    await page.goto(URL + '/early' + hash)
    return page
  }
  const fill = async (page, email) => {
    const next = () => page.click('section:not([hidden]) .next')
    await next(); await next(); assert.match(await page.textContent('section[data-step=topics] .wrong'), /at least one/)
    for (const n of [1, 0]) await page.locator('.pills button').nth(n).click(); await next()
    await page.focus('#minutes'); await page.keyboard.press('ArrowRight'); assert.equal(await page.textContent('.figure b'), '60'); await next()
    await page.fill('#find', 'Union select explained'); await page.keyboard.press('Enter')
    await page.fill('#email', 'no'); await page.keyboard.press('Enter'); assert.match(await page.textContent('section[data-step=email] .wrong'), /Type an email/)
    await page.fill('#email', email); await page.keyboard.press('Enter'); assert.match(await page.textContent('section[data-step=email] .wrong'), /Tick/)
    await page.check('#agree'); await page.check('#helps'); await page.click('#join')
  }
  const calm = { reducedMotion: 'reduce' }
  let page = await visit({ viewport: { width: 1280, height: 800 } })
  await page.waitForSelector('#hook:not([hidden])'); await page.keyboard.press('Enter')
  await fill(page, 'ann@example.com')
  await page.click('#skip'); await page.waitForSelector('#code')
  await page.reload(); await page.waitForSelector('#code')                                                       // a phone does this while someone reads their mail
  assert.equal(await page.textContent('#sent-to'), 'ann@example.com')
  await page.fill('#code', '00000000'); await page.waitForFunction(() => /not the code/.test(document.querySelector('section[data-step=code] .wrong').textContent))
  await page.fill('#code', code('ann@example.com')); await page.waitForURL(URL + '/', { timeout: 20000 })
  assert.equal(await page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.settings.picks.join() === [s.topics[1].id, s.topics[0].id].join())), true)
  assert(await page.evaluate(() => fetch('/api/account').then(r => r.json()).then(a => a.helps_since)))
  await page.waitForFunction(() => document.getElementById('title').textContent !== 'Your topics' && !document.getElementById('nav').hidden, null, { timeout: 15000 })      // the feed, not the first run

  await page.getByRole('heading', { name: 'Three things to know' }).waitFor()
  assert.equal(await page.evaluate(() => sessionStorage.length), 0)
  await page.goto(URL + '/early'); await page.click('text=Open my feed'); await page.waitForURL(URL + '/')      // the same link on another day

  page = await visit({ ...calm, viewport: { width: 390, height: 700 }, isMobile: true, hasTouch: true })      // a phone, and without movement
  await fill(page, 'bob@example.com'); await page.click('#skip'); await page.waitForSelector('#code')
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  page = await visit(calm); await fill(page, 'cleo@example.com'); await page.click('#skip')                     // no place is left
  await page.waitForSelector('#mine'); assert.equal(await page.textContent('#mine'), 'cleo@example.com')
  page = await visit(calm, '#invited'); await page.fill('#email', 'bob@example.com'); await page.check('#agree'); await page.click('#join')
  await page.click('#skip'); await page.waitForSelector('#code'); await page.fill('#code', code('bob@example.com')); await page.waitForURL(URL + '/', { timeout: 20000 })
  assert.deepEqual(errors, [])
  await browser.close(); console.log('early: all well')
})().catch(e => { console.error(e); process.exit(1) })
