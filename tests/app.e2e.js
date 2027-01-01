// End to end test of the new tab: node tests/app.e2e.js
// Runs the real extension in Chromium against a small mock of the feed server (see SPEC.md).
// PORT=8790 uses another port, SHOTS=folder also saves screenshots.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const os = require('node:os')
const path = require('node:path')

let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }
const { chromium } = playwright

const PORT = Number(process.env.PORT || 8787)
const SHOTS = process.env.SHOTS
const SOURCE = path.join(__dirname, '..', 'extension')
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'deepcut-e2e-'))

// Fixture: three fields, six topics. Every topic has 8 videos of 12, 35 and 80 minutes, and one shared video.
const EVIL = '<img src=x onerror="window.hacked=1"> & <b>bold</b>'
const NAMES = [['ai-agents', 'AI agents', 'AI engineering'], ['llm-evals', 'LLM evals', 'AI engineering'], ['type-design', 'Type design', 'Design'],
  ['motion', 'Motion design', 'Design'], ['compilers', 'Compilers', 'Programming'], ['databases', 'Database internals', 'Programming']]
const video = (topic, n) => ({
  id: n === 7 ? 'shared' : `${topic}-${n}`, title: topic === 'ai-agents' && n === 0 ? EVIL : `${topic} talk number ${n}`, channel: `Channel ${n}`,
  views: n === 1 ? null : 1200 * (n + 1), published: n ? `${n}mo ago` : 'Streamed 2y ago', secs: [720, 2100, 4800][n % 3], score: 1 - n / 10,
  why: ['topic is in the title', 'under 25,000 views', 'a year or more old'], parts: { match: 1, niche: 0.8, hype: 0 },
})
function fixture() {
  const at = Math.floor(Date.now() / 1000) - 7200
  return {
    version: 1,
    topics: NAMES.map(([id, name, group]) => ({ id, name, group, custom: false, at, count: 8 })),
    feeds: Object.fromEntries(NAMES.map(([id]) => [id, { at, reader: 'Python', videos: [...Array(8).keys()].map(n => video(id, n)) }])),
    candidates: {},
  }
}

// Mock server
const data = fixture()
// Known to the server only, and never fetched
data.topics.push({ id: 'jazz', name: 'Jazz', group: 'Music', custom: false, at: null, count: 0 })
const mock = { ratings: {}, job: null, polls: 0, refreshed: [], added: 0, block: false, refused: [], server: null }

function answer(req, res, body) {
  const send = (code, value) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)) }
  const origin = req.headers.origin
  if (origin && !origin.startsWith('chrome-extension://') || req.method !== 'GET' && req.headers['x-feed'] !== '1') {
    mock.refused.push(req.method + ' ' + req.url)
    return send(403, { error: 'Not allowed.' })
  }
  const route = req.method + ' ' + req.url
  if (route === 'GET /state') return send(200, { version: 1, topics: data.topics, job: mock.job })
  if (route === 'GET /ratings') return send(200, { ratings: mock.ratings })
  if (route === 'GET /feed') {
    // A good rating moves that video to the front, as the real ranking could.
    const feeds = Object.fromEntries(Object.entries(data.feeds).map(([id, feed]) => [id, { ...feed, videos: feed.videos
      .filter(v => mock.ratings[v.id]?.good !== false)
      .sort((a, b) => Number(mock.ratings[b.id]?.good === true) - Number(mock.ratings[a.id]?.good === true)) }]))
    return send(200, { feeds })
  }
  if (route === 'GET /job') {
    if (mock.job?.state === 'running') {
      mock.polls++
      mock.job.done = Math.min(mock.job.total, mock.job.done + 3)
      if (mock.block && mock.job.done > 3) Object.assign(mock.job, { state: 'failed', message: 'YouTube asked for a check, so the update stopped.' })
      else if (mock.job.done === mock.job.total) {
        for (const id of mock.job.topics) data.feeds[id] = { at: Date.now() / 1000, reader: 'Python', videos: [{ ...video(id, 1), id: id + '-new', title: id + ' brand new' }, ...(data.feeds[id]?.videos ?? [])] }
        Object.assign(mock.job, { state: 'done', message: 'Found new videos.' })
      }
    }
    return send(200, { job: mock.job })
  }
  if (route === 'POST /refresh') {
    if (mock.job?.state === 'running') return send(409, { error: 'An update is already running.' })
    mock.refreshed.push(body.topics)
    mock.job = { state: 'running', done: 0, total: 10, topics: body.topics, fresh: [], message: '' }
    return send(202, { job: mock.job })
  }
  if (route === 'POST /topics') {
    mock.added++
    if (data.topics.some(t => t.name.toLowerCase() === body.name.toLowerCase())) return send(409, { error: 'You already have that topic.' })
    const topic = { id: body.name.toLowerCase().replaceAll(' ', '-'), name: body.name, group: 'Custom', custom: true, at: null, count: 0 }
    data.topics.push(topic)
    return send(201, { topic })
  }
  if (req.method === 'DELETE' && req.url.startsWith('/topics/')) {
    const id = req.url.slice(8)
    data.topics = data.topics.filter(t => t.id !== id)
    delete data.feeds[id]
    return send(200, { ok: true })
  }
  if (route === 'POST /rate') {
    const { id, ...rating } = body
    if (rating.good === null) delete mock.ratings[id]
    else mock.ratings[id] = rating
    return send(200, { ok: true })
  }
  send(404, { error: 'Not found.' })
}
const startServer = () => new Promise((resolve, reject) => {
  mock.server = http.createServer((req, res) => {
    let text = ''
    req.on('data', part => { text += part })
    req.on('end', () => answer(req, res, text ? JSON.parse(text) : {}))
  })
  mock.server.once('error', reject).listen(PORT, '127.0.0.1', resolve)
})
const stopServer = () => new Promise(resolve => { mock.server.close(resolve); mock.server.closeAllConnections() })

// A copy of the extension with the fixture as its saved feed
function copyExtension() {
  const dir = path.join(TMP, 'extension')
  fs.cpSync(SOURCE, dir, { recursive: true })
  fs.writeFileSync(path.join(dir, 'saved-feed.json'), JSON.stringify(fixture()))
  for (const file of ['api.js', 'manifest.json']) {
    const full = path.join(dir, file)
    fs.writeFileSync(full, fs.readFileSync(full, 'utf8').replaceAll('127.0.0.1:8787', '127.0.0.1:' + PORT))
  }
  return dir
}

/** Runs in the page: every visible text whose colour is too close to what is behind it. */
function lowContrast() {
  const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true })
  const rgba = color => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = color; pen.fillRect(0, 0, 1, 1); return [...pen.getImageData(0, 0, 1, 1).data] }
  const light = rgb => rgb.slice(0, 3).map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4).reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0)
  const behind = node => { for (; node; node = node.parentElement) { const c = rgba(getComputedStyle(node).backgroundColor); if (c[3] === 255) return c } return [255, 255, 255] }
  return [...document.querySelectorAll('body *')].filter(node => node.checkVisibility() && !node.closest(':disabled, [aria-disabled=true], .sr, .skip')
    && [...node.childNodes].some(child => child.nodeType === 3 && child.data.trim())).map(node => {
    const [a, b] = [light(rgba(getComputedStyle(node).color)), light(behind(node))].sort((x, y) => y - x)
    return [node.textContent.slice(0, 40), Number(((a + .05) / (b + .05)).toFixed(2))]
  }).filter(([, ratio]) => ratio < 4.5)
}

let passed = 0
async function step(name, run) {
  try { await run() } catch (error) { console.error('FAIL ' + name); throw error }
  passed++
  console.log('ok   ' + name)
}
async function until(check, what) {
  for (let i = 0; i < 100; i++) {
    if (await check()) return
    await new Promise(done => setTimeout(done, 100))
  }
  assert.fail('Timed out: ' + what)
}

async function main() {
  const dir = copyExtension()
  const context = await chromium.launchPersistentContext(path.join(TMP, 'profile'), {
    channel: 'chromium', headless: true, viewport: { width: 1280, height: 800 },
    args: ['--disable-extensions-except=' + dir, '--load-extension=' + dir],
  })
  const problems = []
  // Thumbnails and the stopped server fail on purpose; anything else is a bug.
  await context.route('https://i.ytimg.com/**', route => route.abort())
  const openTab = async () => {
    const page = await context.newPage()
    page.on('pageerror', error => problems.push(String(error)))
    page.on('console', message => { if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) problems.push(message.text()) })
    await page.goto('chrome://newtab')
    await page.locator('h1:not(:empty)').waitFor()
    return page
  }
  const titles = page => page.locator('.grid h2').allTextContents()
  const button = (page, name) => page.getByRole('button', { name, exact: true })
  const focused = page => page.evaluate(() => document.activeElement.getAttribute('aria-label') || document.activeElement.textContent)
  const shot = async (page, name) => {
    if (!SHOTS) return
    fs.mkdirSync(SHOTS, { recursive: true })
    await page.evaluate(() => scrollTo(0, 0))
    for (const width of [400, 1280]) for (const colorScheme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 850 })
      await page.emulateMedia({ colorScheme })
      await page.screenshot({ path: path.join(SHOTS, `${name}-${width}-${colorScheme}.png`) })
    }
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.emulateMedia({ colorScheme: 'light' })
  }

  let page = await openTab()

  await step('first run with the server off: topics by field, at least one needed', async () => {
    assert.equal(await page.locator('.group h2').count(), 3)
    assert.equal(await page.locator('.pick').count(), 6)
    assert.ok(await page.locator('#done').isDisabled())
    await page.locator('#offline').waitFor()
    assert.match(await page.locator('#offline').textContent(), /python3 server\/server\.py/)
    assert.ok(await page.locator('#add').isHidden())
    await shot(page, 'first-run')
  })

  await step('picking by keyboard leads to an evenly mixed feed', async () => {
    await button(page, 'AI agents').focus()
    await page.keyboard.press('Space')
    await button(page, 'Type design').focus()
    await page.keyboard.press('Enter')
    await page.locator('#done').focus()
    await page.keyboard.press('Enter')
    const topics = await page.locator('.topic').allTextContents()
    assert.deepEqual(topics.slice(0, 4), ['AI agents', 'Type design', 'AI agents', 'Type design'])
    assert.equal(topics.length, 15)                    // 8 + 8, the shared video once
  })

  await step('data is shown as text, never as markup', async () => {
    assert.equal((await titles(page))[0], EVIL)
    assert.equal(await page.evaluate(() => window.hacked), undefined)
    assert.match(await page.locator('.grid a').first().getAttribute('href'), /^https:\/\/www\.youtube\.com\/watch\?v=ai-agents-0$/)
    const first = await page.locator('.grid li').first().innerText()
    assert.match(first, /Channel 0, 1\.2K views, Streamed 2 years ago/)
    assert.match(first, /It has under 25,000 views and is a year or more old\./)
  })

  await step('hide keeps the other cards in place, moves focus to Undo, and can be undone', async () => {
    const before = await titles(page)
    const place = () => page.locator('.grid li').nth(4).evaluate(li => [li.offsetLeft, li.offsetTop, li.offsetWidth, li.offsetHeight])
    const box = await place()
    await button(page, 'Not for me: ' + before[2]).click()
    assert.match(await focused(page), /^Undo/)
    assert.deepEqual(await place(), box)
    await page.keyboard.press('Enter')
    assert.deepEqual(await titles(page), before)
    assert.equal(await page.evaluate(() => document.activeElement.tagName), 'A')
  })

  await step('ratings made offline are sent when the server comes back on focus', async () => {
    await button(page, 'Not for me: type-design talk number 0').click()
    await button(page, 'Good: ai-agents talk number 3').click()
    assert.deepEqual(mock.ratings, {})
    await startServer()
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
    await page.locator('#offline').waitFor({ state: 'hidden' })
    assert.equal(mock.ratings['type-design-0'].good, false)
    assert.equal(mock.ratings['ai-agents-3'].good, true)
    assert.equal(mock.ratings['ai-agents-3'].topic, 'ai-agents')
  })

  await step('a changed order waits while the cards are in use', async () => {
    await button(page, 'Show them').waitFor()
    assert.equal((await titles(page))[0], EVIL)
    await button(page, 'Show them').click()
    assert.equal((await titles(page))[0], 'ai-agents talk number 3')
  })

  await step('a rating shows in the order on the next load only', async () => {
    const before = await titles(page)
    await button(page, 'Good: type-design talk number 4').click()
    await until(() => mock.ratings['type-design-4'], 'rating to arrive')
    assert.deepEqual(await titles(page), before)
    await until(() => page.evaluate(() => JSON.parse(localStorage.getItem('deepcut.cache')).feeds['type-design'].videos[0].id === 'type-design-4'), 'cache to update')
    await page.reload()
    await page.locator('.grid').waitFor()
    assert.equal((await titles(page))[1], 'type-design talk number 4')
    assert.equal(await button(page, 'Good: type-design talk number 4').getAttribute('aria-pressed'), 'true')
    await shot(page, 'feed')
  })

  await step('the length filter works, and is remembered', async () => {
    await page.getByLabel('Over an hour').check()
    const clocks = await page.locator('.clock').allTextContents()
    assert.ok(clocks.length && clocks.every(c => c === '1:20:00'))
    await page.reload()
    await page.locator('.grid').waitFor()
    assert.ok(await page.getByLabel('Over an hour').isChecked())
    await page.getByLabel('Any', { exact: true }).check()
  })

  await step('saving, the saved list, and undo there', async () => {
    await button(page, 'Save: ai-agents talk number 3').click()
    await page.locator('#nav [data-view=saved]').click()
    assert.deepEqual(await titles(page), ['ai-agents talk number 3'])
    await button(page, 'Save: ai-agents talk number 3').click()
    assert.match(await focused(page), /^Undo/)
    await page.keyboard.press('Enter')
    assert.deepEqual(await titles(page), ['ai-agents talk number 3'])
    assert.equal(await page.locator('#saved-count').textContent(), '1')
  })

  await step('get new videos shows progress, then the new videos', async () => {
    await page.locator('#nav [data-view=feed]').click()
    await page.mouse.move(5, 5)
    await button(page, 'Get new videos').click()
    await until(async () => await page.locator('#progress').getAttribute('data-text') === '3 of 10 pages', 'progress')
    await shot(page, 'progress')
    await page.getByText('Found new videos.').waitFor()
    assert.ok((await titles(page)).includes('ai-agents brand new'))
    const polls = mock.polls
    await page.waitForTimeout(1500)
    assert.equal(mock.polls, polls, 'polling must stop with the job')
  })

  await step('a stopped job says why and keeps the feed', async () => {
    mock.block = true
    const before = await titles(page)
    await button(page, 'Get new videos').click()
    await page.getByText('YouTube asked for a check').waitFor()
    assert.deepEqual(await titles(page), before)
    mock.block = false
  })

  await step('adding a topic picks it and gets its videos; a duplicate is explained', async () => {
    await page.locator('#nav [data-view=topics]').click()
    await page.getByLabel('Add your own topic').fill('ai agents')
    await page.keyboard.press('Enter')
    await page.getByText('You already have that topic.').waitFor()
    const added = mock.added
    await page.getByLabel('Add your own topic').fill('Sourdough')
    await page.evaluate(() => { const form = document.getElementById('add'); form.requestSubmit(); form.requestSubmit() })
    await page.getByText('Found new videos.').waitFor()
    assert.equal(mock.added, added + 1, 'pressing Enter twice adds once')
    assert.equal(await button(page, 'Sourdough').getAttribute('aria-pressed'), 'true')
    await shot(page, 'topics')
    await page.locator('#done').click()
    assert.ok((await titles(page)).includes('sourdough brand new'))
  })

  await step('deleting a topic asks first, in the page', async () => {
    await page.locator('#nav [data-view=topics]').click()
    await button(page, 'Delete Sourdough').click()
    assert.equal(await focused(page), 'Keep')
    await page.keyboard.press('Enter')
    assert.equal(await focused(page), 'Delete Sourdough')
    await page.keyboard.press('Enter')
    await button(page, 'Delete').click()
    await page.getByText('Deleted Sourdough.').waitFor()
    assert.equal(await button(page, 'Sourdough').count(), 0)
    assert.ok(!data.topics.some(t => t.id === 'sourdough'))
    assert.equal(await page.evaluate(() => document.activeElement.id), 'name')
  })

  await step('empty states: no topics, and nothing of a length', async () => {
    for (const name of ['AI agents', 'Type design']) await button(page, name).click()
    await page.locator('#nav [data-view=feed]').click()
    await page.getByText('No topics picked.').waitFor()
    await shot(page, 'empty')
    await button(page, 'Pick topics').click()
    await button(page, 'Compilers').click()
    await page.locator('#done').click()
    for (const title of await titles(page)) if (/number [258]$/.test(title)) await button(page, 'Not for me: ' + title).click()
    await page.getByLabel('Over an hour').check()
    await page.getByText('Nothing over an hour.').waitFor()
    await button(page, 'Show any length').click()
    assert.ok((await titles(page)).length)
  })

  await step('hiding every card offers a way on', async () => {
    for (const title of await titles(page)) await button(page, 'Not for me: ' + title).click()
    await page.getByText('You have been through everything here.').waitFor()
  })

  await step('a picked topic without videos is fetched at once, and another tab follows', async () => {
    await page.locator('#nav [data-view=topics]').click()
    assert.equal(await page.locator('.pick small').count(), 1)
    await button(page, 'Jazz no videos yet').click()
    await button(page, 'Compilers').click()
    await button(page, 'Database internals').click()
    await page.locator('#done').click()
    await page.getByText('Getting videos for Jazz.').first().waitFor()
    assert.deepEqual(mock.refreshed.at(-1), ['jazz'])
    assert.ok(await page.locator('#missing').isVisible())
    const other = await openTab()
    await until(async () => /of 10 pages/.test(await other.locator('#progress').getAttribute('data-text')), 'progress in the other tab')
    for (const tab of [page, other]) await until(async () => (await titles(tab)).includes('jazz brand new'), 'new videos')
    assert.ok(await page.locator('#missing').isHidden())
    await other.close()
  })

  await step('a stopped update is not tried again until the user asks', async () => {
    delete data.feeds.jazz
    mock.block = true
    await page.reload()
    await page.getByText('No videos for Jazz right now.').waitFor()
    const before = mock.refreshed.length
    await button(page, 'Get videos').click()
    await page.getByText('YouTube asked for a check').waitFor()
    for (const view of ['saved', 'feed']) await page.locator(`#nav [data-view=${view}]`).click()
    await page.waitForTimeout(300)
    assert.equal(mock.refreshed.length, before + 1)
    mock.block = false
  })

  await step('picks and updates from another tab reach this one', async () => {
    const other = await openTab()
    await other.locator('#nav [data-view=topics]').click()
    await button(other, 'LLM evals').click()
    await until(async () => (await page.locator('#title').textContent()).includes('LLM evals'), 'title to change')
    await button(other, 'LLM evals').click()
    await until(async () => !(await page.locator('#title').textContent()).includes('LLM evals'), 'title to change back')
    // The server got new videos for another tab: coming back shows them.
    data.feeds.databases = { ...data.feeds.databases, at: Date.now() / 1000 + 60, videos: [{ ...video('databases', 1), id: 'db-late', title: 'late arrival' }, ...data.feeds.databases.videos] }
    await page.mouse.move(5, 5)
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
    await until(async () => (await titles(page)).includes('late arrival'), 'videos from the other tab')
    await other.close()
  })

  await step('a server restarted during an update does not leave a stuck message', async () => {
    await button(page, 'Get new videos').click()
    await page.locator('#progress').waitFor()
    mock.job = null
    await page.getByText('The feed server was restarted').waitFor()
    assert.ok(await page.locator('#progress').isHidden())
  })

  await step('a server that stops during an update ends the progress and the polling', async () => {
    await button(page, 'Get new videos').click()
    await page.locator('#progress').waitFor()
    await stopServer()
    await page.locator('#offline').waitFor()
    assert.ok(await page.locator('#progress').isHidden())
    await page.locator('#nav [data-view=topics]').click()
    await button(page, 'Jazz').click()
    await page.reload()
    await page.locator('#offline').waitFor()
    await page.locator('#nav [data-view=topics]').click()
    assert.equal(await button(page, 'Jazz').count(), 0, 'a dead end is not offered')
    await page.getByText('2 more topics need the feed server').waitFor()     // Jazz, and Compilers with every video hidden
    mock.job = null
    await startServer()
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
    await button(page, 'Jazz no videos yet').waitFor()
  })

  await step('odd videos: long, right to left, no views, old data, three digits', async () => {
    const kept = data.feeds.databases
    const old = Date.now() / 1000 - 400 * 86400
    const odd = (id, rest) => ({ ...video('databases', 1), id, ...rest })
    data.feeds.databases = { at: old, videos: [
      odd('odd1', { title: 'W'.repeat(100), channel: 'C'.repeat(90), views: 0, published: '9d ago', secs: 6660 }),
      odd('odd2', { title: 'مقدمة في قواعد البيانات', channel: 'قناة', views: 1, published: '11mo ago', why: ['topic is in the title'] }),
      odd('odd3', { title: 'データベース入門', channel: '', views: null, published: '', why: ['shares "index" with videos you liked', 'from a channel you liked'] }),
      odd('odd4', { secs: 6660, why: null, parts: null }), odd('odd5', { secs: 6660 })] }
    await page.reload()
    await page.getByText('データベース入門').waitFor()
    const text = async title => page.locator('.grid li', { hasText: title }).innerText()
    assert.match(await text('WWW'), /, 0 views, 1 year ago/)
    assert.match(await text('مقدمة'), /1 view, 2 years ago/)
    assert.match(await text('مقدمة'), /It has a word for this topic in its title\./)
    assert.match(await text('データ'), /It has "index" in its title, like videos you liked and is from a channel you liked\./)
    assert.equal(await page.getByText('مقدمة').evaluate(a => getComputedStyle(a).direction), 'rtl')
    for (const width of [360, 640, 1280]) {
      await page.setViewportSize({ width, height: 800 })
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'sideways at ' + width)
      assert.ok(await page.locator('.mins').evaluateAll(all => all.every(m => m.getBoundingClientRect().right <= m.parentElement.getBoundingClientRect().right)), 'minutes cut off at ' + width)
    }
    data.feeds.databases = kept
  })

  await step('keyboard focus is never under the message bar, also at 200% zoom', async () => {
    await page.setViewportSize({ width: 640, height: 400 })
    await page.locator('#nav [data-view=topics]').click()
    await page.getByLabel('Add your own topic').fill('x')
    await page.keyboard.press('Enter')
    await page.getByText('at least 2 letters').waitFor()
    await page.getByRole('button', { name: 'Add topic' }).focus()
    for (let i = 0; i < data.topics.length; i++) {
      await page.keyboard.press('Tab')
      assert.ok(await page.evaluate(() => document.activeElement.getBoundingClientRect().bottom <= document.getElementById('dock').getBoundingClientRect().top), await focused(page))
    }
    await page.setViewportSize({ width: 1280, height: 800 })
  })

  await step('full storage still keeps picks', async () => {
    await page.evaluate(() => {
      let size = 1 << 20
      while (size > 1) try { localStorage.setItem('fill' + Math.random(), 'x'.repeat(size)) } catch { size >>= 1 }
    })
    await page.locator('#nav [data-view=topics]').click()
    for (const name of ['AI agents', 'LLM evals', 'Motion design']) await button(page, name).click()
    const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('deepcut.picks')))
    assert.ok(stored.includes('motion'))
    await page.evaluate(() => { for (const key of Object.keys(localStorage)) if (key.startsWith('fill')) localStorage.removeItem(key) })
    for (const name of ['AI agents', 'LLM evals', 'Motion design']) await button(page, name).click()
  })

  await step('text contrast is at least 4.5 in both themes', async () => {
    for (const colorScheme of ['light', 'dark']) for (const view of ['feed', 'topics']) {
      await page.emulateMedia({ colorScheme })
      await page.locator(`#nav [data-view=${view}]`).click()
      assert.deepEqual(await page.evaluate(lowContrast), [], `${view}, ${colorScheme}`)
    }
    await page.emulateMedia({ colorScheme: 'light' })
  })

  await step('the server stopping shows the quiet panel and keeps the feed', async () => {
    await page.locator('#nav [data-view=topics]').click()
    await button(page, 'Motion design').click()
    await page.locator('#done').click()
    const before = await titles(page)
    await stopServer()
    await button(page, 'Get new videos').click()
    await page.locator('#offline').waitFor()
    assert.deepEqual(await titles(page), before)
    await shot(page, 'offline')
  })

  await step('the page reconnects by itself within 15 seconds', async () => {
    await startServer()
    await page.locator('#offline').waitFor({ state: 'hidden', timeout: 20000 })
    await stopServer()
  })

  await step('no sideways scrolling from 360 to 1920 pixels', async () => {
    for (const view of ['feed', 'saved', 'topics']) {
      await page.locator(`#nav [data-view=${view}]`).click()
      for (const width of [360, 600, 860, 1024, 1920]) {
        await page.setViewportSize({ width, height: 800 })
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${view} at ${width}`)
      }
    }
    await page.setViewportSize({ width: 1280, height: 800 })
  })

  await step('broken storage falls back to the first run', async () => {
    await page.evaluate(() => {
      for (const key of ['picks', 'saved', 'ratings', 'unsent', 'length', 'cache']) localStorage.setItem('deepcut.' + key, '{broken')
    })
    await page.reload()
    await page.locator('.pick').first().waitFor()
    await page.evaluate(() => {
      localStorage.setItem('deepcut.picks', '["motion","gone"]')
      for (const key of ['saved', 'ratings', 'unsent', 'length', 'cache']) localStorage.setItem('deepcut.' + key, '[1]')
    })
    await page.reload()
    await page.locator('.grid').waitFor()
    assert.equal((await titles(page)).length, 8)
  })

  await step('the web demo runs from saved data, without server features', async () => {
    const web = http.createServer((req, res) => {
      const file = path.join(dir, path.basename(req.url))
      if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end()
      const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' }
      res.writeHead(200, { 'Content-Type': types[path.extname(file)] ?? 'application/octet-stream' }).end(fs.readFileSync(file))
    })
    await new Promise(resolve => web.listen(0, '127.0.0.1', resolve))
    for (const inline of [false, true]) {
      const demo = await context.newPage()
      demo.on('pageerror', error => problems.push(String(error)))
      const calls = []
      demo.on('request', request => { if (request.url().includes(':' + PORT + '/')) calls.push(request.url()) })
      if (inline) await demo.addInitScript(saved => { localStorage.clear(); window.DEEPCUT_DATA = saved }, { ...fixture(), topics: fixture().topics.slice(0, 2) })
      await demo.goto(`http://127.0.0.1:${web.address().port}/newtab.html`)
      await demo.locator('.pick').first().waitFor()
      assert.equal(await demo.locator('.pick').count(), inline ? 2 : 6)
      assert.match(await demo.locator('#demo').innerText(), /demo with saved videos/)
      await button(demo, 'LLM evals').click()
      await demo.locator('#done').click()
      await button(demo, 'Not for me: llm-evals talk number 1').click()
      for (const id of ['#offline', '#refresh-box', '#add']) assert.ok(await demo.locator(id).isHidden(), id)
      await demo.locator('#nav [data-view=saved]').click()
      await demo.locator('#nav [data-view=feed]').click()
      assert.ok(!(await titles(demo)).includes('llm-evals talk number 1'))
      assert.deepEqual(calls, [])
      await demo.close()
    }
    // A sandboxed frame has no storage at all.
    const host = await context.newPage()
    host.on('pageerror', error => problems.push(String(error)))
    await host.goto(`http://127.0.0.1:${web.address().port}/manifest.json`)
    const inlined = fs.readFileSync(path.join(dir, 'newtab.html'), 'utf8').replace('<script src="store.js">', () =>
      `<script>window.DEEPCUT_DATA = ${JSON.stringify({ ...fixture(), topics: [...fixture().topics, { id: 'jazz', name: 'Jazz', group: 'Music' }] }).replaceAll('<', '\\u003c')}</script><script src="store.js">`)
    await host.evaluate(html => {
      const frame = document.createElement('iframe')
      frame.setAttribute('sandbox', 'allow-scripts allow-popups')
      frame.srcdoc = html
      document.body.append(frame)
    }, inlined)
    const frame = host.frameLocator('iframe')
    await frame.getByRole('button', { name: 'Compilers', exact: true }).click()
    assert.equal(await frame.getByText('Jazz').count(), 0)
    await frame.locator('#done').click()
    await frame.getByRole('button', { name: 'Not for me: compilers talk number 1', exact: true }).click()
    await frame.getByRole('button', { name: 'Save: compilers talk number 2', exact: true }).click()
    await frame.locator('#nav [data-view=saved]').click()
    assert.deepEqual(await frame.locator('.grid h2').allTextContents(), ['compilers talk number 2'])
    await host.close()
    web.close()
  })

  assert.deepEqual(problems, [], 'page errors')
  assert.deepEqual(mock.refused, [], 'requests the real server would refuse')
  await context.close()
  console.log(`\n${passed} checks passed.`)
}

main().catch(error => { console.error(error); process.exitCode = 1 }).finally(() => {
  fs.rmSync(TMP, { recursive: true, force: true })
  process.exit()
})
