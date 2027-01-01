// Records docs/demo.mp4 and the screenshots: node tools/record_demo.js
// Everything is the real extension, the real server and the real library, with collecting turned off. The browser can't
// reach YouTube either, so the plain tiles show instead of thumbnails. Needs Playwright, Python 3 and an ffmpeg with H.264.
// PORT=8791 uses another port, FFMPEG another ffmpeg, and OUT another folder than docs/.
const { execFileSync, spawn } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }

const ROOT = path.join(__dirname, '..')
const OUT = path.resolve(process.env.OUT || path.join(ROOT, 'docs'))
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'deepcut-video-'))
const PORT = Number(process.env.PORT || 8791)
const SIZE = { width: 1280, height: 720 }
const PICKS = ['AI agents', 'Databases', 'Compilers']
const QUERY = 'black holes'
// The answers in the taste test go by place, and the server shuffles the places. So nobody chose who wins in the video.
const WOULD_WATCH = [true, false, true, true, false, true, false, true, false, true]
const wait = ms => new Promise(done => setTimeout(done, ms))

async function startServer(name) {
  const child = spawn('python3', [path.join(ROOT, 'server', 'server.py')], {
    cwd: ROOT, stdio: ['ignore', 'ignore', 'inherit'],
    env: { ...process.env, PORT: String(PORT), DEEPCUT_COLLECT: 'off', STATE_DIR: path.join(TMP, name), PYTHONDONTWRITEBYTECODE: '1' },
  })
  const stop = () => new Promise(done => { if (child.exitCode !== null) return done(); child.once('exit', done); child.kill() })
  for (let i = 0; i < 150 && child.exitCode === null; i++) {
    const state = await fetch(`http://127.0.0.1:${PORT}/api/state`).then(r => r.json(), () => null)
    // Another Deepcut on this port would end our own server, so check that it is still running.
    if (state && child.exitCode === null) {
      console.log(`${state.counts.videos} videos, ranked by ${state.engine}`)
      return stop
    }
    await wait(100)
  }
  await stop()
  throw new Error('The server did not start.')
}

/** The extension, talking to this script's server. */
function copyExtension() {
  const dir = path.join(TMP, 'extension')
  fs.cpSync(path.join(ROOT, 'app'), dir, { recursive: true })
  for (const name of ['api.js', 'manifest.json']) {
    const file = path.join(dir, name)
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replaceAll('127.0.0.1:8787', '127.0.0.1:' + PORT))
  }
  return dir
}

/** A server and a browser that have never been used, for one run. */
async function fresh(name, dir, viewport, run) {
  const stop = await startServer(name)
  let context
  try {
    context = await playwright.chromium.launchPersistentContext(path.join(TMP, name + '-profile'), {
      channel: 'chromium', headless: true, viewport, colorScheme: 'light', locale: 'en-US',
      args: ['--disable-extensions-except=' + dir, '--load-extension=' + dir, '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
    })
    await context.route(/^https:/, route => route.abort())
    const page = await context.newPage()
    page.setDefaultTimeout(15000)
    page.on('pageerror', error => { console.error('Error in the page:', error); process.exitCode = 1 })
    await page.goto('chrome://newtab')
    await page.locator('.pick').first().waitFor()          // shown once the server has answered
    await run(page)
  } finally {
    await context?.close()
    await stop()
  }
}

/** A headless browser has no pointer, so draw one that follows the real mouse events. */
function drawPointer() {
  const pointer = document.createElement('div')
  pointer.style.cssText = 'position:fixed;z-index:99;left:0;top:0;pointer-events:none;translate:640px 500px'
  pointer.innerHTML = '<svg width="26" height="30" viewBox="0 0 26 30"><path d="M2 2v22l6-5 4 9 4-2-4-9h8z" fill="#111" stroke="#fff" stroke-width="2"/></svg>'
  document.body.append(pointer)
  addEventListener('mousemove', event => { pointer.style.translate = `${event.clientX - 2}px ${event.clientY - 2}px` }, true)
  addEventListener('mousedown', () => { pointer.style.scale = '.8' }, true)
  addEventListener('mouseup', () => { pointer.style.scale = '1' }, true)
}

/** The mouse, moving like a hand does. */
function hand(page) {
  let x = 640, y = 500
  const ease = t => t * t * (3 - 2 * t)
  async function move(toX, toY, time = 250 + Math.hypot(toX - x, toY - y) * .6) {
    const [fromX, fromY, start] = [x, y, Date.now()]
    for (let t = 0; t < 1;) {
      t = Math.min(1, (Date.now() - start) / time)
      await page.mouse.move(fromX + (toX - fromX) * ease(t), fromY + (toY - fromY) * ease(t))
      await wait(12)
    }
    [x, y] = [toX, toY]
  }
  const scroll = (to, time) => page.evaluate(([to, time]) => new Promise(done => {
    const from = scrollY, start = performance.now()
    to = Math.max(0, Math.min(to, document.documentElement.scrollHeight - innerHeight))
    if (Math.abs(to - from) < 2) return done()
    requestAnimationFrame(function step(now) {
      const t = Math.min(1, Math.max(0, (now - start) / time))
      scrollTo(0, from + (to - from) * t * t * (3 - 2 * t))
      if (t < 1) requestAnimationFrame(step)
      else done()
    })
  }), [to, time])
  /** Scrolls only when the target is not fully on screen, and then puts it in the middle, or its top in view if it is tall. */
  async function see(target, time = 700) {
    await target.waitFor()
    // The sidebar and the bar at the bottom stay where they are, so scrolling would not help.
    if (await target.evaluate(node => { for (; node; node = node.parentElement) if (/fixed|sticky/.test(getComputedStyle(node).position)) return true })) return
    const box = await target.boundingBox(), top = await page.evaluate(() => scrollY)
    if (box.y >= 20 && box.y + box.height <= SIZE.height - 20) return
    await scroll(top + box.y - Math.max(24, (SIZE.height - box.height) / 2), time)
    await wait(120)
  }
  return {
    see, scroll,
    async click(target) {
      await see(target)
      const box = await target.boundingBox()
      await move(box.x + Math.min(box.width / 2, 90), box.y + box.height / 2)
      await page.mouse.down()
      await wait(80)
      await page.mouse.up()
    },
    /** Takes a slider by its handle and brings it to each place, resting there. Places go from 0 to 1. */
    async drag(slider, places, rest) {
      await see(slider)
      const box = await slider.boundingBox(), thumb = 24
      const at = place => box.x + thumb / 2 + place * (box.width - thumb), middle = box.y + box.height / 2
      await move(at(await slider.evaluate(n => (n.value - n.min) / (n.max - n.min))), middle)
      await page.mouse.down()
      for (const place of places) {
        await move(at(place), middle, 750)
        await wait(rest)
      }
      await page.mouse.up()
    },
  }
}

/** Saves every frame the browser paints, with its time. Returns a function that stops and writes the video. */
async function record(page) {
  const frames = []
  const cdp = await page.context().newCDPSession(page)
  cdp.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const file = path.join(TMP, `frame-${String(frames.length).padStart(5, '0')}.jpg`)
    fs.writeFileSync(file, Buffer.from(data, 'base64'))
    frames.push({ file, at: metadata.timestamp })
    cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {})
  })
  // The window must be larger than the page, or the recording loses its bottom edge. ffmpeg crops the rest.
  const { windowId } = await cdp.send('Browser.getWindowForTarget')
  await cdp.send('Browser.setWindowBounds', { windowId, bounds: { width: SIZE.width + 100, height: SIZE.height + 300 } })
  await wait(300)
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 95 })
  return async out => {
    await cdp.send('Page.stopScreencast')
    const end = Date.now() / 1000
    const list = frames.map((f, i) => `file '${f.file}'\nduration ${Math.max(.001, (frames[i + 1]?.at ?? end) - f.at).toFixed(4)}`)
    list.push(`file '${frames.at(-1).file}'`)
    fs.writeFileSync(path.join(TMP, 'frames.txt'), list.join('\n'))
    execFileSync(process.env.FFMPEG || 'ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(TMP, 'frames.txt'),
      '-vf', `fps=30,crop=${SIZE.width}:${SIZE.height}:0:0,format=yuv420p`, '-c:v', 'libx264', '-crf', '20', '-preset', 'slow', '-movflags', '+faststart', out])
    console.log(`${path.relative(ROOT, out)}: ${(end - frames[0].at).toFixed(1)} s from ${frames.length} frames, ${fs.statSync(out).size >> 10} KB`)
  }
}

/** Names for what is on screen, shared by the stills and the video. */
function parts(page) {
  return {
    pick: name => page.locator('.pick').filter({ hasText: new RegExp('^' + name) }).first(),
    nav: view => page.locator(`#nav [data-view=${view}]`),
    card: n => page.locator('.grid > li').nth(n),
    action: (item, name) => item.getByRole('button', { name: new RegExp('^' + name) }).first(),
    preview: () => page.locator('#preview li').allInnerTexts(),
  }
}

async function takeStills(page) {
  const { pick, nav, card, action } = parts(page)
  const shot = async (name, from = 'body') => {
    await page.mouse.move(2, 2)
    await page.evaluate(from => { document.activeElement?.blur(); scrollTo(0, document.querySelector(from).getBoundingClientRect().top + scrollY - 20) }, from)
    await wait(400)
    await page.screenshot({ path: path.join(OUT, `screenshot-${name}.png`) })
  }
  for (const name of PICKS) await pick(name).click()
  await page.locator('#done').click()
  await card(0).waitFor()
  await shot('feed')

  for (const [n, name] of [[0, 'Good'], [1, 'Good'], [2, 'Good'], [3, 'Good'], [4, 'Good'], [5, 'Not for me'], [6, 'Good'], [7, 'Not for me']]) await action(card(n), name).click()
  await wait(1000)                                 // the ratings are on their way to the server
  await nav('taste').click()
  await page.locator('#preview li').first().waitFor()
  await page.locator('#tune-niche_views').fill('4.7')
  await page.locator('#preview em:not(:empty)').first().waitFor()
  await wait(600)
  await shot('taste', '.part:has(.tuning)')

  await nav('test').click()
  await page.locator('.choices .pick').first().click()
  await page.locator('.finish').waitFor()
  const questions = await page.locator('.grid > li').all()
  // Only the questions: a still of the result would look like a claim about who is better.
  for (const [i, item] of questions.slice(0, 3).entries()) await action(item, WOULD_WATCH[i] ? 'Would watch' : 'Wouldn').click()
  await shot('test')
}

async function play(page) {
  await page.evaluate(drawPointer)
  const { pick, nav, card, action, preview } = parts(page)
  const { click, see, scroll, drag } = hand(page)
  const save = await record(page)

  // Three topics
  await wait(900)
  for (const name of PICKS) await click(pick(name))
  await wait(300)
  await click(page.locator('#done'))
  await card(0).waitFor()
  await wait(1400)

  // Why the first video is here, with the numbers, and a rating
  await click(card(0).locator('summary'))
  await see(card(0))
  await wait(2200)
  await click(action(card(0), 'Good'))
  await wait(500)

  // Hide one, and bring it back
  await see(card(2))
  await click(action(card(2), 'Not for me'))
  await wait(1100)
  await click(action(card(2), 'Undo'))
  await wait(700)

  // Find
  await scroll(0, 600)
  await click(nav('find'))
  await click(page.locator('#query'))
  await page.keyboard.type(QUERY, { delay: 75 })
  await page.locator('#results .grid').waitFor()
  await wait(1700)

  // Your taste: the preview follows the sliders
  await click(nav('taste'))
  await page.locator('#preview li').first().waitFor()
  await wait(900)
  const before = await preview()
  await see(page.locator('.tuning'), 900)
  await wait(300)
  await drag(page.locator('#tune-niche_views'), [.45, .92], 1100)
  await drag(page.locator('#tune-depth'), [0], 1600)
  if ((await preview()).join() === before.join()) throw new Error('The sliders did not change the preview.')
  await scroll(0, 600)

  // The taste test, through to who picked what
  await click(nav('test'))
  await page.locator('.choices .pick').first().waitFor()
  await wait(900)
  await click(page.locator('.choices .pick').first())
  await page.locator('.finish').waitFor()
  await wait(900)
  const questions = await page.locator('.grid > li').all()
  for (const [i, item] of questions.entries()) await click(action(item, WOULD_WATCH[i] ? 'Would watch' : 'Wouldn'))
  await wait(200)
  await click(page.locator('.finish .solid'))
  await page.locator('.sides').waitFor()
  await wait(2600)
  await scroll(460, 1200)
  await wait(2200)
  await save(path.join(OUT, 'demo.mp4'))
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  try {
    const dir = copyExtension()
    await fresh('stills', dir, { width: 1280, height: 860 }, takeStills)
    await fresh('video', dir, SIZE, play)
  } finally { fs.rmSync(TMP, { recursive: true, force: true }) }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
