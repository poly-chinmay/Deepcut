// End to end test of the app: node tests/app.e2e.js
// Runs the real extension, the page on the local address and the web demo in Chromium, against tests/mock_server.js.
// PORT=8790 uses another port, SHOTS=folder also saves screenshots.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { makeMock, makeVideo, EVIL } = require('./mock_server.js')

let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }
const { chromium } = playwright

const PORT = Number(process.env.PORT || 8787)
const SHOTS = process.env.SHOTS
const APP = path.join(__dirname, '..', 'app')
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'deepcut-e2e-'))
const mock = makeMock()

/** The extension, on the test's port. */
function copyExtension() {
  const dir = path.join(TMP, 'extension')
  fs.cpSync(APP, dir, { recursive: true })
  for (const file of ['api.js', 'manifest.json']) {
    const full = path.join(dir, file)
    fs.writeFileSync(full, fs.readFileSync(full, 'utf8').replaceAll('127.0.0.1:8787', '127.0.0.1:' + PORT))
  }
  return dir
}

/** The demo as one file, as tools/build_demo.py makes it, with a small made-up library. */
function demoPage() {
  const read = file => fs.readFileSync(path.join(APP, file), 'utf8')
  const topics = [{ id: 'ai-agents', name: 'Agents', group: 'Tech', terms: ['agents'] }, { id: 'type', name: 'Type design', group: 'Design', terms: ['type'] }]
  // Titles differ enough not to count as the same talk.
  const words = 'amber birch cedar dune ember fjord grove heath inlet jetty knoll lagoon marsh north orchard prairie quarry ridge summit tundra'.split(' ')
  const videos = topics.flatMap(t => words.map((w, n) => ({ ...makeVideo(t.id, t.name, n), id: `${t.id}-${n}`, title: n ? `${t.name} ${w} ${words[(n + 7) % 20]} lecture` : `${t.name} ${EVIL}`, channel: `Channel ${w}`, channel_id: 'UC' + w, views: 900 * (n + 1) })))
  const searches = topics.flatMap(t => [0, 1].map(q => ({ topic: t.id, query: 'q' + q, at: 1, ids: videos.filter(v => v.id.startsWith(t.id + '-')).map(v => v.id).slice(q * 10, q * 10 + 10) })))
  const library = JSON.stringify({ version: 2, at: 1798700000, topics, searches, videos, channels: words.map(w => ({ id: 'UC' + w, name: 'Channel ' + w, topics: [] })) }).replaceAll('<', '\\u003c')
  const data = `<script>window.DEEPCUT_LIBRARY = ${library}; window.DEEPCUT_ENGINE = '${fs.readFileSync(path.join(APP, 'engine.wasm')).toString('base64')}'</script><script>${read('engine.js').replace('export ', '')}</script>`
  const css = read('app.css').replace(/url\((fonts\/[\w-]+\.woff2)\)/g, (_, file) => `url(data:font/woff2;base64,${fs.readFileSync(path.join(APP, file)).toString('base64')})`)
  return read('index.html').replace(/<link rel="stylesheet"[^>]*>/, () => `<style>${css}</style>`)
    .replace('<script', () => data + '<script').replace(/<script src="([^"]+)"><\/script>/g, (_, file) => `<script>${read(file)}</script>`)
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
  await context.route('https://i.ytimg.com/**', route => route.abort())
  await context.route('https://www.youtube.com/**', route => route.fulfill({ contentType: 'text/html', body: '<title>A video</title>' }))
  const openPage = async address => {
    const page = await context.newPage()
    page.on('pageerror', error => problems.push(String(error)))
    // Thumbnails and the stopped server fail on purpose; anything else is a bug.
    page.on('console', message => { if (['error', 'warning'].includes(message.type()) && !/Failed to load resource|That is broken|Error: (You already|Something went wrong in)/.test(message.text())) problems.push(message.text()) })
    await page.goto(address)
    return page
  }
  const openTab = async () => { const page = await openPage('chrome://newtab'); await page.locator('#view > :not(.loading)').first().waitFor(); return page }
  const titles = page => page.locator('.grid h2').allTextContents()
  const ids = page => page.locator('.grid article h2 a').evaluateAll(all => all.map(a => new URL(a.href).searchParams.get('v')))
  const button = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' })
  const focused = page => page.evaluate(() => document.activeElement.getAttribute('aria-label') || document.activeElement.textContent)
  const go = (page, view) => page.locator(`:is(#nav, #lanes) [data-view=${view}]:visible`).first().click()
  const wake = page => page.evaluate(() => window.dispatchEvent(new Event('focus')))
  const sent = (text, what = text) => until(() => mock.calls.includes(text), what)
  const shot = async (page, name) => {
    if (!SHOTS) return
    fs.mkdirSync(SHOTS, { recursive: true })
    for (const width of [1440, 820, 390]) for (const colorScheme of ['light', 'dark']) {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme })
      await page.evaluate(() => scrollTo(0, 0))
      await page.waitForTimeout(300)
      await page.screenshot({ path: path.join(SHOTS, `${name}-${width}-${colorScheme}.png`) })
    }
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.emulateMedia({ colorScheme: 'light' })
  }

  let page = await openTab()

  await step('first run with the server off says how to start it', async () => {
    await page.getByText('Deepcut is not running yet.').waitFor()
    assert.match(await page.locator('#offline').innerText(), /start\.(sh|bat)/)
    assert.ok(await page.locator('#nav').isHidden())
    await shot(page, 'first-off')
  })

  await step('first run: topics appear by themselves, and at least one is needed', async () => {
    await mock.start(PORT)
    await wake(page)
    await page.locator('.pick').first().waitFor()
    assert.equal(await page.locator('.group h2').count(), 5)
    assert.ok(await page.locator('#done').isDisabled())
    await button(page, /^AI agents/).focus()
    await page.keyboard.press('Space')
    assert.match(await focused(page), /^AI agents/, 'focus stays')
    assert.equal(await button(page, /^AI agents/).getAttribute('aria-pressed'), 'true')
    await button(page, /^Type design/).click()
    await shot(page, 'first')
    await page.locator('#done').click()
    await page.locator('.grid').first().waitFor()
    await until(() => mock.settings.onboarded && mock.settings.picks.length === 2, 'settings on the server')
  })

  await step('the feed mixes topics, and data is text, never markup', async () => {
    assert.deepEqual((await page.locator('.topic').allTextContents()).slice(0, 4), ['AI agents', 'Type design', 'AI agents', 'Type design'])
    await go(page, 'find')
    await page.getByLabel('Search all videos').fill('onerror')
    await page.getByText('1 video for').waitFor()
    assert.deepEqual(await titles(page), [EVIL])
    assert.equal(await page.evaluate(() => window.hacked), undefined)
    await go(page, 'feed')
    await shot(page, 'feed')
  })

  await step('hide keeps the other cards in place, moves focus to Undo, and can be undone', async () => {
    const before = await titles(page), id = (await ids(page))[2]
    const where = () => page.locator('.grid li').nth(4).evaluate(li => [li.offsetLeft, li.offsetTop, li.offsetWidth, li.offsetHeight])
    const box = await where()
    await button(page, 'Not for me: ' + before[2]).click()
    assert.match(await focused(page), /^Undo/)
    assert.deepEqual(await where(), box)
    await sent(`rate ${id} false`)
    await page.keyboard.press('Enter')
    assert.deepEqual(await titles(page), before)
    await sent(`rate ${id} null`)
  })

  await step('opening a video keeps it under Continue watching; Back returns to the same place and asks', async () => {
    const [, , title] = await titles(page), id = (await ids(page))[2]
    await page.locator('.grid h2 a').nth(2).click()
    await page.waitForURL(/youtube/)
    await page.goBack()
    await sent(`started ${id} true`)          // kept in the outbox if the page was left too soon
    await page.getByText('How was it? ' + title).waitFor()
    assert.equal((await titles(page))[2], title, 'the card is still there')
    assert.ok(await page.locator('.grid li').nth(2).getByText('Started', { exact: true }).isVisible())
    assert.ok(await page.locator('.shelf').isHidden(), 'nothing moves while the question is open')
    await button(page, 'Not finished').click()
    await page.reload()
    await page.locator('.shelf').waitFor()
    await shot(page, 'continue')
    assert.equal(await page.locator('.shelf h3').innerText(), title)
    assert.ok(!(await titles(page)).includes(title), 'it is in one place only')
    await button(page, 'Finished: ' + title).click()
    await sent(`watched ${id} true`)
    await button(page, 'Good').click()
    await sent(`rate ${id} true`)
    assert.ok(await page.locator('.shelf').isHidden())
    Object.assign(mock, { watched: [], ratings: {} })
    await page.reload()
    await page.locator('.grid').first().waitFor()
  })

  await step('the server hears which cards were on screen, and not the ones further down', async () => {
    await page.evaluate(() => scrollTo(0, 0))          // a reload keeps the scroll position
    mock.shown = {}
    await page.reload()
    const all = await ids(page)
    await until(() => mock.shown[all[0]], 'the first card to be reported')
    assert.ok(!mock.shown[all.at(-1)], 'the last card was never on screen')
  })

  await step('a channel can be followed and hidden from a card, by keyboard too', async () => {
    const [title] = await titles(page)
    await button(page, 'More: ' + title).focus()
    await page.keyboard.press('Enter')
    await page.keyboard.press('Tab')
    assert.equal(await focused(page), 'Mark as watched')
    await shot(page, 'menu')
    await page.keyboard.press('Escape')
    assert.equal(await focused(page), 'More: ' + title)
    const before = (await titles(page)).length
    await page.keyboard.press('Enter')
    await button(page, /^Hide Channel/).click()
    const hidden = await page.locator('.slot').count()
    assert.ok(hidden > 1, 'its other cards go too')
    await until(() => Object.values(mock.channels).some(c => c.rule === 'block'), 'the rule to arrive')
    await button(page, /^Undo/).first().click()
    assert.equal((await titles(page)).length, before)
    await until(() => !Object.keys(mock.channels).length, 'the rule to go')
    await button(page, 'More: ' + title).click()
    await button(page, /^Follow Channel/).click()
    await until(() => Object.values(mock.channels).some(c => c.rule === 'follow'), 'the follow to arrive')
  })

  await step('new videos are offered when the cards are in use, and shown at once when not', async () => {
    const before = await ids(page)
    mock.addVideo('ai-agents', { id: 'fresh-1', title: 'Fresh one', views: 8000, secs: 4800 })
    await wake(page)
    await page.getByText(/more videos? for your feed/).waitFor()
    assert.deepEqual(await ids(page), before)
    await button(page, 'Show').click()
    assert.ok((await ids(page)).includes('fresh-1'))
    await page.reload()
    await page.locator('.grid').first().waitFor()
    await page.mouse.move(5, 5)
    mock.addVideo('ai-agents', { id: 'fresh-2', title: 'Fresh two', views: 8000, secs: 4800 })
    await wake(page)
    await until(async () => (await ids(page)).includes('fresh-2'), 'the newest video')
  })

  await step('a section has its own screen, is in the feed only when picked, and Back leaves it', async () => {
    await go(page, 'comedy')
    await page.getByRole('heading', { name: 'Comedy', exact: true }).waitFor()
    await page.getByText('Stand-up and sketches.').waitFor()
    assert.ok((await titles(page)).every(title => title.startsWith('Comedy')))
    await shot(page, 'section')
    const [first] = await titles(page), [id] = await ids(page)
    await button(page, 'Not for me: ' + first).click()
    await sent(`rate ${id} false`)
    await page.goBack()
    assert.ok(!(await titles(page)).some(title => title.startsWith('Comedy')), 'the feed is only the picked topics')
    await go(page, 'topics')
    await page.locator('#view .pick').first().waitFor()
    const before = await page.evaluate(() => state.settings.picks), comedy = page.locator('#view').getByRole('button', { name: /^Comedy/ })
    await comedy.click()
    await page.locator('#done').click()
    await until(async () => (await titles(page)).some(title => title.startsWith('Comedy')), 'the picked section in the feed')
    await page.evaluate(() => { change('settings', [{ picks: ['comedy'] }]); draw() })          // all that someone picked on the early access page
    await until(async () => { const all = await titles(page); return all.length && all.every(title => title.startsWith('Comedy')) }, 'a feed of only a section')
    await page.evaluate(picks => { change('settings', [{ picks }]); show('topics') }, before)
    await comedy.and(page.locator('[aria-pressed=false]')).waitFor()
    await page.setViewportSize({ width: 1440, height: 800 })
    assert.ok(await page.locator('#nav [data-view=comedy]').isVisible(), 'in the menu when it has room')
    await page.setViewportSize({ width: 1280, height: 800 })
    await go(page, 'feed')
    mock.ratings = {}
  })

  await step('tonight: one pick with its case, one swap, and the same pick in every tab', async () => {
    const pick = page => page.locator('.tonight h2').textContent(), night = () => mock.nights[0]
    await page.locator('#nav [data-view=tonight][data-new]').waitFor()
    await go(page, 'tonight')
    await page.locator('.tonight .case li').first().waitFor()
    assert.equal(await page.locator('.tonight article').count(), 1)
    assert.equal(await page.locator('#nav [data-new]').count(), 0)
    const first = await pick(page)
    await until(() => night()?.picks.length === 1, 'the pick on the server')
    await shot(page, 'tonight')
    await button(page, 'Pick another').click()
    const second = await pick(page)
    assert.notEqual(second, first)
    assert.ok(await button(page, 'Pick another').count() === 0, 'only one swap')
    await until(() => night().picks.length === 2, 'the swap on the server')
    await button(page, 'Undo').click()
    assert.equal(await pick(page), first)
    await until(() => night().picks.length === 1, 'the undo on the server')
    const other = await openTab()
    await go(other, 'tonight')
    assert.equal(await pick(other), first)
    await other.close()
    // The next night this one is among the earlier ones, and another video has its place.
    night().night = '2020-01-01'
    await wake(page)
    await page.locator('.crate li', { hasText: first }).waitFor()
    assert.notEqual(await pick(page), first)
    await until(() => mock.nights.length === 2, 'the new night on the server')         // or it arrives after the next line
    mock.nights = []
    // The page may still be busy with the last time it woke up. Then it doesn't ask again, so wake it until it does.
    await until(async () => { await wake(page); return page.locator('.crate').isHidden() }, 'no earlier nights')
    await go(page, 'feed')
  })

  await step('tonight: what is chosen, and what is said for and against it', async () => {
    const say = await page.evaluate(() => {
      const v = (id, more) => ({ id, title: 'A talk', secs: 3000, score: 1, ...more })
      const choose = (feeds, nights = [], more) => chooseRecord(feeds, Object.keys(feeds), nights, more)?.id
      const night = (...picks) => [{ night: '2020-01-01', picks }]
      return {
        later: ['19 - Optimizers', 'Raft 6.2: Logs', 'Oral History, Part 2', '#15 - Planning', 'Lecture II', 'Databases III (2020)', 'Lecture10 Rome Part 1', 'Biology [2 of 11]', 'LLM Inference (12): Rewards',
          'COMPILER DESIGN -18', 'Graphics 17 - Shaders', 'Bare Metal Series 7.2', 'Ch 14: Momentum', 'Source Dive// 005', 'Scratch 5: Scaling', 'Building an OS - 7 - GCC'].map(isLaterPart),
        whole: ['Lecture 1: Start', 'Revolution I', '10 years of Go', 'Events (DEBS 2021)', 'One agent, 47 use cases', 'Web 2.0 is over', 'Lecture Series 2022', 'Part 1 of 3', 'World War II', 'Apollo 11: The Landing', 'Joint Venture Ep.62: A Column', 'History, 1760-1851', 'In video 4K'].map(isLaterPart),
        pitch: ['A filter, MEGA DEMO', 'Chisels (for sale)', 'Introducing Dynamo', 'Democracy in Rome', 'The launchpad'].map(isPitch),
        part: choose({ a: [v('x', { score: 2, title: 'Part 2' }), v('y')] }),
        long: choose({ a: [v('x', { score: 2, secs: 9000 }), v('y')] }),
        wanted: choose({ a: [v('x', { score: 2, secs: 9000 }), v('y')] }, [], { length: 'long' }),
        turn: choose({ a: [v('x', { score: 1.05 })], b: [v('y')] }, night({ id: 'z', topic: 'a', title: '' })),
        strong: choose({ a: [v('x', { score: 1.5 })], b: [v('y')] }, night({ id: 'z', topic: 'a', title: '' })),
        again: choose({ a: [v('x', { score: 2 }), v('y')] }, night({ id: 'x', topic: 'a', title: '' })),
        sameTalk: choose({ a: [v('x', { score: 1.1, title: 'Building coding agents from scratch' }), v('y', { title: 'Poetry' })] }, night({ id: 'z', topic: 'b', title: 'Building coding agents from scratch, again' })),
        loved: choose({ a: [v('x', { views: 9000, usual: 1000 })], b: [v('y', { score: 1.03, views: 1000, usual: 1000 })] }),
        taught: choose({ a: [v('x')], b: [v('y', { score: 1.02 })] }, [1, 2, 3, 4].map(n => ({ night: '2020-01-0' + n, picks: [{ id: 'z' + n, topic: n > 2 ? 'a' : 'b', title: '', secs: 3000 }] })).concat([{ night: '2019-01-01', picks: [{ id: 'q', topic: 'a', title: '', secs: 3000 }] }]), { outcome: p => p.topic === 'a' ? 1 : -1 }),
        onlyPart: choose({ a: [v('x', { title: 'Part 2' })] }),
        none: choose({ a: [] }) ?? null,
        old: makeCase(v('x', { place: 1, views: 500, usual: 100, published_at: Date.now() / 1000 - 9.5 * 365 * 86400, parts: { match: 1, lasting: 1, hype: 0 }, why: ['from a channel you follow'], channel: 'Me' }), { name: 'Jazz', count: 1200 }),
        inside: [{ substance: .8, moment: { at: 2141, title: 'A case study' } }, { substance: .2, moment: null }].map(inside => makeCase(v('x', { inside }), { name: 'Jazz', count: 5 }).reasons[0]),
        poor: makeCase(v('x', { secs: 1000, views: 90000, place: 30 }), { name: 'Jazz', count: 5 }),
      }
    })
    assert.deepEqual([new Set(say.later), new Set(say.whole)], [new Set([true]), new Set([false])])
    assert.deepEqual([say.part, say.long, say.wanted, say.turn, say.strong, say.again, say.sameTalk, say.loved, say.onlyPart, say.none], ['y', 'y', 'x', 'y', 'x', 'y', 'y', 'x', 'x', null])
    assert.equal(say.taught, 'x', 'a topic that was liked comes before one that was not')
    assert.deepEqual(say.pitch, [true, true, true, false, false])
    assert.deepEqual(say.old, { reasons: ['You follow Me.', 'Of the 1,200 videos Deepcut has for Jazz, it ranks first for you.', 'It has 5 times the views that Me usually gets.', 'It has only 500 views, so it is easy to miss.'], catch: 'It is 9 years old, so some details may be out of date.' })
    assert.deepEqual(say.inside, ['It has a chapter called “A case study”, at 35:41.', '50 minutes leaves room to go deep.'])
    assert.equal(say.poor.reasons.length, 1)
  })

  await step('a learning path starts with the first video, follows what is watched, and can change', async () => {
    await go(page, 'learn')
    await shot(page, 'learn')
    await button(page, /^Type design/).click()
    await page.locator('.steps').waitFor()
    assert.deepEqual(await page.locator('.step-name h2').allTextContents(), ['1. Go further', '2. Go deep'])
    assert.equal(await page.locator('.steps h3').count(), 6)
    await page.getByText('no video yet for this step: Start here.').waitFor()
    assert.deepEqual(mock.paths, {}, 'looking does not start it')
    await shot(page, 'path')
    await page.locator('.lead .watch').click()
    await page.waitForURL(/youtube/)
    await page.goBack()
    await page.locator('.steps').waitFor()
    await sent('path type-design on')
    const [first] = mock.paths['type-design'].steps[0].videos
    await page.locator('#note-acts').getByText('Good').click()
    await page.getByText('1 of 6 watched.').waitFor()
    await sent(`watched ${first} true`)
    const there = () => mock.paths['type-design'].steps[1].videos, [second] = there()
    await page.locator(`[data-key="swap-${second}"]`).click()
    await until(() => !there().includes(second) && there().length === 3, 'another video')
    await button(page, 'Undo').click()
    await until(() => there().includes(second), 'undo')
    await page.locator(`[data-key="done-${first}"]`).focus()
    await page.keyboard.press('Enter')
    await page.getByText('6 videos, about').waitFor()
    assert.match(await focused(page), /^Finished: /, 'focus stays')
    await page.reload()
    await page.getByText('6 videos, about').waitFor()
    await button(page, 'All paths').click()
    await button(page, /^Type design.*0 of 6 watched/s).click()
    await button(page, 'Leave this path').click()
    await sent('path type-design off')
    await page.getByRole('heading', { name: 'Learn', exact: true }).waitFor()
    await button(page, /^AI agents/).click()
    await page.getByText('None of its videos fits a step.').waitFor()
    await go(page, 'feed')
    Object.assign(mock, { ratings: {}, watched: [], started: [] })
    await wake(page)
    await page.waitForTimeout(300)
  })

  await step('the length filter works, and is remembered', async () => {
    await page.getByLabel('Over an hour').check()
    const clocks = await page.locator('.clock').allTextContents()
    assert.ok(clocks.length && clocks.every(c => c === '1:20:00'))
    await until(() => mock.settings.length === 'long', 'length on the server')
    await page.reload()
    await page.locator('.grid').first().waitFor()
    assert.ok(await page.getByLabel('Over an hour').isChecked())
    await page.getByLabel('Any', { exact: true }).check()
  })

  await step('saving, the saved list, and undo there', async () => {
    const [, title] = await titles(page)
    await button(page, 'Save: ' + title).click()
    await go(page, 'saved')
    assert.deepEqual(await titles(page), [title])
    await shot(page, 'saved')
    await button(page, 'Save: ' + title).click()
    assert.match(await focused(page), /^Undo/)
    await page.keyboard.press('Enter')
    assert.deepEqual(await titles(page), [title])
    assert.equal(await page.locator('#saved-count').textContent(), '1')
    await until(() => mock.saved.length === 1, 'the saved video')
  })

  await step('find: results, nothing found, an error with Try again, and Back returns to the query', async () => {
    await go(page, 'find')
    await page.getByText('Search the whole library.').waitFor()
    await page.getByLabel('Search all videos').fill('compilers talk')
    await page.getByText('The 40 best matches for').waitFor()
    await shot(page, 'find')
    await page.locator('.grid h2 a').first().click()
    await page.waitForURL(/youtube/)
    await page.goBack()
    await page.getByText('The 40 best matches for').waitFor()
    await page.getByLabel('Search all videos').fill('worked')
    const moment = page.locator('.moments .jump')
    await moment.waitFor()
    assert.match(await moment.getAttribute('href'), /&t=3725s$/)
    assert.match(await moment.textContent(), /^Play from 1:02:05: <img/)
    await shot(page, 'moments')
    await page.getByLabel('Search all videos').fill('zzz')
    await page.getByText('Nothing for “zzz”.').waitFor()
    mock.broken = 'find'
    await page.getByLabel('Search all videos').fill('motion')
    await page.getByText('That did not work.').waitFor()
    mock.broken = ''
    await button(page, 'Try again').click()
    await page.getByText('The 40 best matches for').waitFor()
    await page.goBack()
    assert.equal(await page.locator('#title').textContent(), 'Saved', 'Back moves between screens')
  })

  await step('ask: a request in plain words gives three videos with reasons, others on request, and the same ones after Back', async () => {
    await go(page, 'ask')
    await page.locator('#request').fill('35 minutes, funny')
    await page.keyboard.press('Enter')
    await page.locator('.three').waitFor()
    assert.equal(await page.locator('.heard').textContent(), 'You asked for: about 35 minutes and funny.')
    const first = await titles(page)
    assert.equal(first.length, 3)
    assert.ok(first.every(title => title.startsWith('Comedy')))
    assert.match(await page.locator('.three .why summary').first().textContent(), /It is 35 minutes long, is from a comedy channel/)
    await shot(page, 'ask')
    await button(page, 'Show three others').click()
    await until(async () => (await titles(page)).join() !== first.join(), 'three others')
    const others = await titles(page)
    assert.ok(others.length && others.every(title => !first.includes(title)))
    await page.locator('.three h2 a').first().click()
    await page.waitForURL(/youtube/)
    await page.goBack()
    await page.locator('.three').waitFor()
    assert.deepEqual(await titles(page), others)
    await button(page, 'Not finished').click()
    await page.locator('#request').fill('zebras')
    await button(page, 'Ask').last().click()
    await page.getByText('Deepcut has nothing on “zebras” yet.').waitFor()
    await page.locator('#request').fill('zebras, 35 minutes')
    await page.keyboard.press('Enter')
    await page.getByText(/nothing on “zebras” yet, so these go by the rest: about 35 minutes/).waitFor()
    await page.locator('#request').fill('hm')
    mock.broken = 'ask'
    await page.keyboard.press('Enter')
    await page.getByText('Something went wrong in the server').waitFor()
    mock.broken = ''
    for (const v of [...mock.started]) mock.started.splice(mock.started.indexOf(v), 1)
  })

  await step('the collector says what it does: idle, working, resting', async () => {
    await go(page, 'feed')
    await page.getByText('Up to date').waitFor()
    await button(page, 'Get new videos').click()
    await page.getByText('Getting new videos', { exact: true }).waitFor()
    await sent('collect ai-agents,type-design')
    assert.ok(await button(page, 'Get new videos').isHidden())
    Object.assign(mock.collector, { state: 'resting', message: '', resting_until: new Date().setHours(23, 59, 0, 0) / 1000 })
    await wake(page)
    await page.getByText(/^Resting until (11:59.PM|23:59)$/).waitFor()
    await shot(page, 'resting')
  })

  await step('topics: a duplicate is explained, a new one is picked and says honestly when videos come', async () => {
    await go(page, 'topics')
    await page.getByLabel('Add your own topic').fill('ai agents')
    await page.keyboard.press('Enter')
    await page.getByText('You already have that topic.').waitFor()
    await page.getByLabel('Add your own topic').fill('Sourdough')
    await page.evaluate(() => { const add = document.querySelector('#add button'); add.click(); add.click() })
    await page.getByText('Added Sourdough.').waitFor()
    assert.equal(mock.calls.filter(c => c === 'topic Sourdough').length, 1, 'pressing Enter twice adds once')
    assert.equal(await button(page, /^Sourdough/).getAttribute('aria-pressed'), 'true')
    assert.match(await page.locator('.wait').innerText(), /YouTube asked for a break, so Deepcut goes on at/)
    Object.assign(mock.collector, { state: 'idle', searches_left: 0 })
    await wake(page)
    await page.locator('.wait', { hasText: 'goes on tomorrow' }).waitFor()
    mock.collector.searches_left = 5
    await wake(page)
    await page.locator('.wait', { hasText: 'some minutes' }).waitFor()
    await shot(page, 'topics')
    mock.addVideo('custom-sourdough', { id: 'bread', title: 'Bread' })
    await page.locator('.wait').waitFor({ state: 'detached', timeout: 15000 })      // the page asks by itself
    await page.locator('#done').click()
    await page.getByRole('link', { name: 'Bread' }).waitFor()
  })

  await step('deleting a topic asks first, in the page', async () => {
    await button(page, 'Save: Bread').click()
    await sent('save bread true')
    await go(page, 'topics')
    await button(page, 'Delete Sourdough').click()
    assert.equal(await focused(page), 'Keep')
    await page.keyboard.press('Enter')
    assert.equal(await focused(page), 'Delete Sourdough')
    await page.keyboard.press('Enter')
    await button(page, 'Delete').click()
    await page.getByText('Deleted Sourdough.').waitFor()
    assert.equal(await button(page, /^Sourdough/).count(), 0)
    assert.equal(await page.evaluate(() => document.activeElement.id), 'name')
    await go(page, 'saved')                       // what was saved from it can still be rated
    await button(page, 'Good: Bread').click()
    await sent('rate bread true')
    delete mock.ratings.bread
    mock.saved = mock.saved.filter(id => id !== 'bread')
  })

  await step('your taste: what was learned, and taking back a rating and a follow', async () => {
    await go(page, 'feed')
    const all = await ids(page)
    for (const i of [0, 1]) await button(page, /^Good: /).nth(i).click()
    await sent(`rate ${all[1]} true`)
    await go(page, 'taste')
    await page.getByText('45 minutes or longer').waitFor()
    await button(page, /^Remove: /).first().click()
    await sent(`rate ${all[1]} null`)
    assert.match(await focused(page), /^Undo: /)
    await page.keyboard.press('Enter')
    await until(() => mock.ratings[all[1]], 'the rating to come back')
    await button(page, /^Unfollow: /).click()
    await until(() => !Object.keys(mock.channels).length, 'the follow to go')
  })

  await step('the sliders rank the preview again, and reset', async () => {
    const preview = () => page.locator('#preview li').allInnerTexts()
    const before = await preview()
    await page.getByLabel('Shortest video').fill('60')
    await until(async () => (await preview()).every(text => /^80/.test(text)), 'only long videos')
    await until(() => mock.settings.tuning.min_secs === 3600, 'the shortest length')
    await page.getByLabel('Hype penalty').focus()
    await page.keyboard.press('ArrowRight')
    await until(() => mock.settings.tuning.hype === -.35, 'a negative weight')
    assert.equal(await page.getByLabel('Hype penalty').getAttribute('aria-valuetext'), 'Stronger')
    await page.getByLabel('Best audience size').fill('4.7')
    await page.getByText('About 50,000 views').waitFor()
    await shot(page, 'taste')
    // An answer from the server that arrives while the hand is still on the slider must not undo it.
    await page.evaluate(() => { const input = document.getElementById('tune-depth'); input.value = '0.6'; input.dispatchEvent(new Event('input')); take({ topics: state.topics, settings: { ...state.settings, tuning: {} } }) })
    await until(() => mock.settings.tuning.depth === .6, 'the last move of the slider')
    await page.evaluate(() => { state.settings.length = 'short'; drawPreview() })
    assert.ok((await preview()).every(text => /^12/.test(text)), 'the preview follows the length filter, like the feed')
    await page.evaluate(() => { state.settings.length = 'any'; drawPreview() })
    await button(page, 'Back to the usual').click()
    await until(() => !Object.keys(mock.settings.tuning).length, 'reset')
    await until(async () => (await preview()).map(t => t.split('\n')[2]).join() === before.map(t => t.split('\n')[2]).join(), 'the old order')
  })

  await step('the taste test hides who picked what until the end', async () => {
    await go(page, 'test')
    await page.getByText('without being told which').waitFor()
    await shot(page, 'test-intro')
    await button(page, 'Compilers').click()
    await page.locator('.finish').waitFor()
    assert.equal(await page.locator('.grid li').count(), 9)
    assert.doesNotMatch(await page.locator('#view').innerText(), /views|Deepcut|picked|\bmin\b/)
    assert.equal(await page.locator('#view a').count(), 0)
    await button(page, /^Would watch: /).first().click()
    assert.ok(await button(page, '8 left to answer').isDisabled())
    await go(page, 'feed'); await go(page, 'test')
    assert.ok(await button(page, '8 left to answer').isVisible(), 'the answers are kept')
    for (const node of (await button(page, /^Wouldn’t: /).all()).slice(1)) await node.click()
    await shot(page, 'test')
    await mock.stop()
    await button(page, 'See whose picks you liked').click()
    await page.getByText('The server is off, so that did not work.').waitFor()
    await mock.start(PORT)
    await button(page, 'See whose picks you liked').click()
    await page.getByText('It is too early to tell.', { exact: false }).waitFor()
    assert.equal(await page.locator('#title').textContent(), 'This time you liked Deepcut’s picks more')
    assert.deepEqual(await page.locator('.huge').allTextContents(), ['1 of 5', '0 of 5'])
    await shot(page, 'test-result')
    const words = (low, high) => page.evaluate(interval => overallPart({ sessions: 8, message: '', deepcut: .6, youtube: .4, interval }).textContent, [low, high])
    assert.match(await words(-.04, .31), /lead is between −4 and \+31 percentage points, with 95% confidence/)
    assert.match(await words(.2, .2), /can’t show how much chance matters/)
  })

  await step('two tabs at once lose nothing', async () => {
    await go(page, 'feed')
    const other = await openPage('chrome://newtab')
    await other.locator('.grid').first().waitFor()
    const before = Object.keys(mock.ratings).length
    const clicked = await Promise.all([page, other].map((tab, half) => tab.evaluate(async half => {
      const fresh = [...document.querySelectorAll('.grid > li')].filter(item => !(item.video.id in state.actions.ratings)).sort((a, b) => a.video.id < b.video.id ? -1 : 1)
      const mine = fresh.slice(half * 8, half * 8 + 8)
      for (const item of mine) { item.querySelector('.acts > button').click(); await new Promise(done => setTimeout(done, Math.random() * 10)) }
      return mine.map(item => item.video.id)
    }, half)))
    await until(() => clicked.flat().every(id => mock.ratings[id]), 'every rating from both tabs')
    assert.ok(Object.keys(mock.ratings).length > before)
    await other.close()
    for (const id of clicked.flat()) delete mock.ratings[id]
    await page.reload()
    await page.locator('.grid').first().waitFor()
  })

  await step('shows how many videos each day brought', async () => {
    const was = { ...mock.collector }
    Object.assign(mock.collector, { added_today: 640, goal: 1000, days: [0, 0, 1000, 1000, 120, 1880, 640].map((n, i) => ({ day: `2027-01-0${i + 1}`, count: n })) })
    await wake(page)
    await page.getByText('640 good new videos today.').waitFor()
    assert.equal(await page.locator('#days li').count(), 7)
    assert.equal(await page.locator('#days li').nth(4).getAttribute('aria-label'), 'Tuesday: 120 new videos')
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/days.png' })
    for (const key of ['added_today', 'goal', 'days']) delete mock.collector[key]
    Object.assign(mock.collector, was)
    await wake(page)
    await page.locator('#days').waitFor({ state: 'hidden' })
  })

  await step('a collector that is turned off is not called up to date', async () => {
    const was = { ...mock.collector }
    Object.assign(mock.collector, { state: 'idle', message: 'Getting new videos is turned off.', queued: 0, last_at: null, searches_left: 0, pages_left: 0 })
    await wake(page)
    await page.getByText('Collecting is off').waitFor()
    assert.ok(await button(page, 'Get new videos').isHidden())
    Object.assign(mock.collector, was)
    await wake(page)
    await page.getByText('Collecting is off').waitFor({ state: 'detached' })
  })

  await step('a slow first answer and a broken screen are explained', async () => {
    mock.broken = 'taste'
    await go(page, 'taste')
    await page.getByText('That did not work.').waitFor()
    mock.broken = ''
    mock.slow = 700
    await button(page, 'Try again').click()
    await page.getByText('Looking at your ratings.').waitFor()
    await page.locator('#preview').waitFor()
    mock.slow = 0
  })

  await step('with the server off the last feed stays, and actions are kept', async () => {
    await go(page, 'feed')
    const before = await ids(page)
    await mock.stop()
    await wake(page)
    await page.locator('#offline').waitFor()
    await page.reload()
    await page.locator('.grid').first().waitFor()
    assert.deepEqual(await ids(page), before)
    mock.calls.length = 0
    const feeds = mock.feeds, list = await titles(page)
    await button(page, 'Save: ' + list[3]).click()
    await button(page, 'Not for me: ' + list[4]).click()
    await button(page, 'Good: ' + list[5]).click()
    await button(page, 'Good: ' + list[5]).click()
    await shot(page, 'offline')
    for (const view of ['find', 'taste', 'test']) { await go(page, view); await page.getByText('This needs the Deepcut server.').waitFor() }
    await shot(page, 'off-screen')
    await page.reload()
    await page.getByText('This needs the Deepcut server.').waitFor()
    await mock.start(PORT)
    await page.locator('#offline').waitFor({ state: 'hidden', timeout: 20000 })            // connects by itself
    await until(() => mock.calls.length >= 3, 'the kept actions')
    assert.deepEqual(mock.calls, [`save ${before[3]} true`, `rate ${before[4]} false`, `rate ${before[5]} null`])
    await page.getByText('Pick a topic to start').waitFor()
    await until(() => mock.feeds > feeds, 'the feed ranked again with the kept ratings')
  })

  await step('a server with too much to do gets its break, and no change is lost', async () => {
    await go(page, 'feed')
    await page.locator('.grid').first().waitFor()
    const list = await titles(page), before = await ids(page)
    mock.calls.length = 0
    mock.busy.push([429, 1])
    await button(page, 'Save: ' + list[6]).click()
    await until(() => mock.calls.length, 'the change after a short wait')
    assert.deepEqual(mock.calls, [`save ${before[6]} true`])
    mock.busy.push([503, 6])                           // longer than one call waits, so the change stays in the outbox
    await button(page, 'Save: ' + list[7]).click()
    await until(() => !mock.busy.length, 'the refusal')
    await button(page, 'Save: ' + list[8]).click()
    await page.waitForTimeout(1500)
    assert.equal(mock.calls.length, 1)                 // nothing is asked during the break
    assert.ok(await page.locator('#offline').isHidden() && !await page.locator('#note').innerText())
    await until(() => mock.calls.length === 3, 'both changes after the break')
    assert.deepEqual(mock.calls.slice(1), [`save ${before[7]} true`, `save ${before[8]} true`])
    for (const n of [6, 7, 8]) await page.evaluate(id => change('save', [id, false]), before[n])
    await until(() => mock.calls.length === 6, 'the clean-up')
  })

  await step('empty states: no topics, nothing of a length, everything hidden', async () => {
    await go(page, 'topics')
    for (const name of [/^AI agents/, /^Type design/]) await button(page, name).click()
    await go(page, 'feed')
    await page.getByText('No topics picked.').waitFor()
    await shot(page, 'empty')
    await button(page, 'Pick topics').click()
    mock.videos.motion = mock.videos.motion.slice(0, 2)
    await button(page, /^Motion/).click()
    await page.locator('#done').click()
    await page.locator('.grid').first().waitFor()
    await page.getByLabel('Over an hour').check()
    await page.getByText('Nothing over an hour.').waitFor()
    await button(page, 'Show any length').click()
    for (const title of await titles(page)) await button(page, 'Not for me: ' + title).click()
    await page.getByText('You have been through everything here.').waitFor()
    await go(page, 'topics')
    await button(page, /^Jazz/).click()
    await button(page, /^Motion/).click()
    await page.locator('#done').click()
    await page.getByText('Your first videos are on their way.').waitFor()
  })

  await step('odd videos: long, right to left, no views, no channel, three digits', async () => {
    const odd = (id, rest) => ({ ...makeVideo('jazz', 'Jazz', 2), id, ...rest })
    mock.videos.jazz = [odd('odd1', { title: 'W'.repeat(100), channel: 'C'.repeat(90), views: 0, secs: 6660, published_at: Date.now() / 1000 - 400 * 86400 }),
      odd('odd2', { title: 'مقدمة في قواعد البيانات', channel: 'قناة', views: 1 }), odd('odd3', { title: 'データベース入門', channel: null, channel_id: null, views: 5, published_at: null }), odd('odd4', { secs: 6660 }),
      odd('odd5', { title: '🚀 Rocket ❤️ 👩‍💻 talk™ 1️⃣ क्‍ष 🇮🇳', channel: 'Fire 🔥', views: 7 }), odd('odd6', { title: '🔥🔥', views: 8 })]
    await wake(page)
    await page.getByText('データベース入門').waitFor()
    assert.match(await page.locator('.grid li', { hasText: 'WWW' }).innerText(), /, 0 views, 1 year ago/)
    assert.equal((await page.locator('h2 a', { hasText: 'Rocket' }).textContent()).trim(), 'Rocket talk™ 1 क्‍ष', 'no emoji')
    await page.getByRole('link', { name: 'Untitled', exact: true }).waitFor()
    assert.ok(!/(?![©®™])\p{Extended_Pictographic}/u.test(await page.evaluate(() => document.body.innerText + [...document.querySelectorAll('[aria-label]')].map(n => n.ariaLabel).join())), 'no emoji anywhere')
    assert.equal(await page.getByText('مقدمة').evaluate(a => getComputedStyle(a).direction), 'rtl')
    assert.ok(await page.locator('.mins').evaluateAll(all => all.every(m => m.getBoundingClientRect().right <= m.parentElement.getBoundingClientRect().right)), 'minutes cut off')
  })

  await step('movement: what flies goes away again, records stop on request, and signing in opens the page', async () => {
    await go(page, 'feed')
    await page.locator('.rest li').nth(1).getByRole('button', { name: /^Good: / }).click()
    await page.waitForFunction(() => document.querySelector('#air').children.length === 1)
    await page.waitForFunction(() => !document.querySelector('#air').children.length)
    assert.ok(await page.evaluate(() => [...document.querySelectorAll('.disc')].every(disc => !disc.style.visibility)), 'the record is back in its sleeve')
    const turning = () => page.evaluate(() => getComputedStyle(document.querySelector('.lead .groove')).animationName)
    assert.equal(await turning(), 'turn')
    await button(page, 'Stop the records').click()
    assert.equal(await turning(), 'none')
    await page.locator('.rest li').nth(2).getByRole('button', { name: /^Good: / }).click()
    assert.equal(await page.evaluate(() => document.querySelector('#air').children.length), 0)
    await button(page, 'Let the records turn').click()
    await page.evaluate(() => sessionStorage.setItem('deepcut.arrive', '4'))
    await page.reload()
    await page.locator('.grid').first().waitFor()
    await page.waitForFunction(() => !document.documentElement.className && !document.querySelector('.hole'))
    assert.equal(await page.evaluate(() => sessionStorage.getItem('deepcut.arrive')), null)
  })

  await step('no sideways scrolling from 360 to 1920 pixels, and contrast is at least 4.5 in both themes', async () => {
    for (const view of ['feed', 'tonight', 'ask', 'saved', 'find', 'topics', 'taste', 'test', 'learn', 'path']) {
      if (view === 'path') await button(page, /^Type design/).click()
      else await go(page, view)
      await page.waitForTimeout(400)
      await page.waitForFunction(() => !document.querySelector('.pool'))          // the new floor is there
      for (const width of [360, 600, 860, 1024, 1920]) {
        await page.setViewportSize({ width, height: 800 })
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${view} at ${width}`)
      }
      for (const colorScheme of ['light', 'dark']) {
        await page.emulateMedia({ colorScheme })
        assert.deepEqual(await page.evaluate(lowContrast), [], `${view}, ${colorScheme}`)
      }
    }
    await page.emulateMedia({ colorScheme: 'light' })
    await page.setViewportSize({ width: 1280, height: 800 })
  })

  await step('keyboard focus is never under the message bar, also at 200% zoom', async () => {
    await page.setViewportSize({ width: 640, height: 400 })
    await go(page, 'topics')
    await page.getByLabel('Add your own topic').fill('x')
    await page.keyboard.press('Enter')
    await page.getByText('at least 2 letters').waitFor()
    await button(page, 'Add topic').focus()
    for (let i = 0; i < mock.topics.length; i++) {
      await page.keyboard.press('Tab')
      assert.ok(await page.evaluate(() => document.activeElement.getBoundingClientRect().bottom <= document.getElementById('dock').getBoundingClientRect().top), await focused(page))
    }
    await page.setViewportSize({ width: 1280, height: 800 })
  })

  await step('broken and full storage do no harm', async () => {
    await page.evaluate(() => { for (const key of ['seen', 'outbox']) localStorage.setItem('deepcut.' + key, '{broken'); localStorage.setItem('deepcut.outbox.1', '{broken') })
    await page.reload()
    await page.locator('#nav').waitFor()
    await page.evaluate(() => { localStorage.setItem('deepcut.seen', '{"topics":5,"feeds":[1],"settings":{"picks":7}}'); localStorage.setItem('deepcut.outbox.2', '{"method":"toString","args":[]}') })
    await page.reload()
    await page.locator('#nav').waitFor()
    await page.evaluate(() => {
      let size = 1 << 20
      while (size > 1) try { localStorage.setItem('fill' + Math.random(), 'x'.repeat(size)) } catch { size >>= 1 }
    })
    await go(page, 'topics')
    await button(page, /^Database/).click()
    await until(() => mock.settings.picks.includes('databases'), 'a pick with full storage')
    await page.evaluate(() => localStorage.clear())
  })

  await step('what version 1 kept in the browser moves to the server once', async () => {
    Object.assign(mock, { settings: { picks: [], length: 'any', tuning: {}, onboarded: false }, saved: [], ratings: {} })
    await page.evaluate(video => {
      localStorage.setItem('deepcut.picks', '["compilers","gone"]')
      localStorage.setItem('deepcut.saved', JSON.stringify([video]))
      localStorage.setItem('deepcut.ratings', '{"compilers-2":{"good":true,"topic":"compilers"}}')
    }, makeVideo('compilers', 'Compilers', 1))
    await page.reload()
    await until(() => mock.settings.onboarded, 'the move')
    assert.deepEqual([mock.settings.picks, mock.saved, mock.ratings['compilers-2'].good], [['compilers'], ['compilers-1'], true])
    assert.equal(await page.evaluate(() => localStorage.getItem('deepcut.picks')), null)
    await page.close()
  })

  await step('the page on the local address works the same', async () => {
    const local = await openPage(`http://127.0.0.1:${PORT}/`)
    await local.locator('.grid').first().waitFor()
    await button(local, /^Good: /).nth(3).click()
    await until(() => Object.keys(mock.ratings).length === 2, 'a rating from the page')
    await local.close()
  })

  await step('the demo runs in a sandboxed frame without storage, and never calls the server', async () => {
    const host = await openPage(`http://127.0.0.1:${PORT}/manifest.json`), calls = []
    host.on('request', request => { if (request.url().includes('/api/')) calls.push(request.url()) })
    await host.evaluate(html => {
      const frame = Object.assign(document.createElement('iframe'), { srcdoc: html, style: 'width:1200px;height:900px' })
      frame.setAttribute('sandbox', 'allow-scripts allow-popups')
      document.body.replaceChildren(frame)
    }, demoPage())
    const demo = host.frameLocator('iframe')
    await demo.locator('.grid').first().waitFor()           // a full feed at once, without picking anything
    await button(demo, 'Got it').click()
    assert.ok(await demo.locator('.hello').isHidden())
    assert.match(await demo.locator('#demo').innerText(), /saved videos/)
    assert.ok(await demo.locator('#library').isHidden() && await demo.locator('#offline').isHidden())
    assert.match((await titles(demo)).join(), /<img src=x/)
    const [first, second] = await titles(demo)
    await button(demo, 'Save: ' + first).click()
    await button(demo, 'Not for me: ' + second).click()
    await go(demo, 'saved')
    assert.deepEqual(await titles(demo), [first])
    await go(demo, 'feed')
    await demo.locator('.grid').first().waitFor()
    assert.ok(!(await titles(demo)).includes(second))
    await go(demo, 'tonight')
    await demo.locator('.tonight .case li').first().waitFor()
    await go(demo, 'find')
    await demo.getByLabel('Search all videos').fill('type cedar')
    await demo.getByText(/2 videos for/).waitFor()
    await go(demo, 'ask')
    await demo.locator('#request').fill('design cedar')
    await demo.locator('#request').press('Enter')
    await demo.locator('.three').waitFor()
    assert.match((await titles(demo))[0], /^Type design cedar/)
    await go(demo, 'learn')
    await button(demo, /^Type design/).click()
    await demo.locator('.steps [data-key^=done]').first().click()
    await demo.getByText(/^1 of \d+ watched/).waitFor()
    await demo.locator('[data-key=leave]').click()
    await go(demo, 'taste')
    await demo.locator('#preview li').first().waitFor()
    await demo.getByLabel('Shortest video').fill('60')
    await demo.locator('#preview li', { hasText: '35 min' }).first().waitFor({ state: 'detached' })
    await button(demo, 'Back to the usual').click()
    await go(demo, 'topics')
    await demo.getByLabel('Add your own topic').fill('lagoon')
    await button(demo, 'Add topic').click()
    await button(demo, /^lagoon [1-9]/).waitFor()
    await go(demo, 'test')
    await button(demo, 'Type design').click()
    await demo.locator('.finish').waitFor()
    for (const node of await button(demo, /^Would watch: /).all()) await node.click()
    await button(demo, 'See whose picks you liked').click()
    assert.deepEqual(await demo.locator('.huge').allTextContents(), ['5 of 5', '5 of 5'])
    assert.equal(await demo.locator('#title').textContent(), 'This time it is a tie')
    assert.deepEqual(calls, [])
    await host.close()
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
