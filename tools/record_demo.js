// Records docs/demo.mp4 and the two screenshots: node tools/record_demo.js
// Everything is the real extension and the real server, except the downloads: a search is answered from
// data/raw.json, so this never contacts YouTube. Needs Playwright, Python 3 and an ffmpeg with H.264.
const { execFileSync, spawn } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }

const ROOT = path.join(__dirname, '..')
const DOCS = path.join(ROOT, 'docs')
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'deepcut-video-'))
const PORT = Number(process.env.PORT || 8791)
const SIZE = { width: 1280, height: 720 }
const wait = ms => new Promise(done => setTimeout(done, ms))

// The whole saved collection stands in for each search, and the real ranking picks what fits the topic.
const SERVER = `
import json, sys, time
sys.path.insert(0, 'server')
import server
raw = json.load(open('data/raw.json', encoding='utf8'))
def download(query):
    time.sleep(1)
    return query
server.scrape.download = download
server.read_pages = lambda topic, pages: (raw, 'Python')
server.main()
`

async function startServer() {
  const child = spawn('python3', ['-c', SERVER], {
    cwd: ROOT, stdio: ['ignore', 'ignore', 'inherit'],
    env: { ...process.env, PORT, STATE_DIR: path.join(TMP, 'state'), PYTHONDONTWRITEBYTECODE: '1' },
  })
  for (let i = 0; i < 50; i++) {
    if (await fetch(`http://127.0.0.1:${PORT}/state`).then(r => r.ok, () => false)) return child
    await wait(100)
  }
  child.kill()
  throw new Error('The server did not start.')
}

function copyExtension() {
  const dir = path.join(TMP, 'extension')
  fs.cpSync(path.join(ROOT, 'extension'), dir, { recursive: true })
  for (const name of ['api.js', 'manifest.json']) {
    const file = path.join(dir, name)
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replaceAll('127.0.0.1:8787', '127.0.0.1:' + PORT))
  }
  return dir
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
  async function move(toX, toY) {
    const [fromX, fromY, start] = [x, y, Date.now()]
    const time = 250 + Math.hypot(toX - x, toY - y) * .6
    for (let t = 0; t < 1;) {
      t = Math.min(1, (Date.now() - start) / time)
      await page.mouse.move(fromX + (toX - fromX) * ease(t), fromY + (toY - fromY) * ease(t))
      await wait(12)
    }
    [x, y] = [toX, toY]
  }
  return {
    async click(target) {
      const box = await target.boundingBox()
      await move(box.x + Math.min(box.width / 2, 90), box.y + box.height / 2)
      await page.mouse.down()
      await wait(90)
      await page.mouse.up()
    },
    scroll: (to, time) => page.evaluate(([to, time]) => new Promise(done => {
      const from = scrollY, start = performance.now()
      requestAnimationFrame(function step(now) {
        const t = Math.min(1, Math.max(0, (now - start) / time))
        scrollTo(0, from + (to - from) * t * t * (3 - 2 * t))
        if (t < 1) requestAnimationFrame(step)
        else done()
      })
    }), [to, time]),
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

async function main() {
  const dir = copyExtension()
  const server = await startServer()
  let context
  try {
    context = await playwright.chromium.launchPersistentContext(path.join(TMP, 'profile'), {
      channel: 'chromium', headless: true, viewport: SIZE, colorScheme: 'light',
      args: ['--disable-extensions-except=' + dir, '--load-extension=' + dir],
    })
    await context.route('https://i.ytimg.com/**', route => route.abort())
    // Stills first, before anything is rated
    const still = await context.newPage()
    await still.setViewportSize({ width: 1280, height: 860 })
    await still.goto('chrome://newtab')
    await still.locator('#add').waitFor()
    for (const name of ['AI agents', 'LLM evals', 'Databases']) await still.getByRole('button', { name, exact: true }).click()
    await still.mouse.move(5, 5)
    await still.screenshot({ path: path.join(DOCS, 'screenshot-topics.png') })
    await still.locator('#done').click()
    await still.locator('.grid').waitFor()
    await still.mouse.move(5, 5)
    await still.screenshot({ path: path.join(DOCS, 'screenshot-feed.png') })
    await still.evaluate(() => localStorage.clear())
    await still.close()

    const page = await context.newPage()
    await page.goto('chrome://newtab')
    await page.locator('#add').waitFor()          // shown once the server has answered
    await page.evaluate(drawPointer)
    const button = name => page.getByRole('button', { name, exact: true })
    const card = n => page.locator('.grid > li').nth(n)
    const { click, scroll } = hand(page)
    const save = await record(page)

    await wait(1200)
    for (const name of ['AI agents', 'LLM evals', 'Databases']) await click(button(name))
    await wait(500)
    await click(page.locator('#done'))
    await wait(1600)

    await click(card(0).locator('summary'))       // why it is here, with the numbers
    await wait(2400)
    await click(card(0).getByRole('button', { name: /^Good/ }))
    await wait(700)
    await scroll(430, 1000)
    await wait(300)
    await click(card(2).getByRole('button', { name: /^Not for me/ }))
    await wait(1300)
    await click(card(2).getByRole('button', { name: /^Undo/ }))
    await wait(900)

    await click(page.getByText('Over an hour', { exact: true }))
    await wait(1600)
    await click(page.getByText('Any', { exact: true }))
    await wait(500)

    await click(page.locator('#nav [data-view=topics]'))
    await wait(400)
    await click(page.locator('#name'))
    await page.keyboard.type('Linux kernel', { delay: 70 })
    await wait(200)
    await click(button('Add topic'))
    await page.locator('#progress').waitFor()
    await page.locator('#progress').waitFor({ state: 'hidden', timeout: 30000 })
    await wait(700)
    await click(page.locator('#done'))
    await wait(900)
    await scroll(430, 1000)
    await wait(2200)
    await save(path.join(DOCS, 'demo.mp4'))
  } finally {
    await context?.close()
    server.kill()
    fs.rmSync(TMP, { recursive: true, force: true })
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
