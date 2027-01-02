// Every screen on phones and in other browsers, by keyboard, and as a screen reader gets it: node tests/browsers.e2e.js chromium (or firefox, webkit)
// Signs in as in the hosted version, against tests/mock_server.js, then goes through every screen and the legal pages.
// Needs axe-core: npm install --no-save playwright@1.63.0 axe-core@4.14.1. SHOTS=folder saves screenshots, ONLY=feed,find looks at a few screens.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { makeMock, makeVideo } = require('./mock_server.js')

let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }
const AXE = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8')

const NAME = process.argv[2] ?? 'chromium', { SHOTS, ONLY } = process.env
const ANN = 'ann@example.com', CODE = '12345678'
const SIZES = { small: [320, 568], phone: [390, 760], sideways: [760, 340], tablet: [820, 1100], desktop: [1280, 800] }
/** The browser must obey the same rules as from the hosted server. */
const CSP = eval(fs.readFileSync(path.join(__dirname, '..', 'hosted', 'app.py'), 'utf8').match(/"Content-Security-Policy": ("[^"]*"\s*"[^"]*")/)[1].replace(/"\s+"/, ''))

const mock = makeMock()
const wrong = []           // everything found, so one run shows all of it
const check = (ok, where, what) => { if (!ok) wrong.push(`${where}: ${what}`) }
const until = async (test, what) => { for (let i = 0; i < 80; i++) { if (await test()) return; await new Promise(done => setTimeout(done, 100)) } assert.fail('Timed out: ' + what) }

/** Runs in the page: what doesn't fit, what is too small for a finger, and what is under something else. */
function measure(isTouch) {
  const found = [], name = node => `${node.tagName.toLowerCase()}${node.id && '#' + node.id} "${(node.ariaLabel || node.textContent).trim().slice(0, 40)}"`
  if (document.documentElement.scrollWidth > innerWidth) {
    const wide = [...document.querySelectorAll('body *')].filter(n => n.checkVisibility() && n.getBoundingClientRect().right > innerWidth + 1 && !n.closest('#lanes, #length, .ideas, .wide, .tile, .sr'))
    found.push(`scrolls sideways: ${wide.slice(0, 3).map(name)}`)
  }
  for (const node of document.querySelectorAll('button, input, summary, select, a[href]:not([aria-hidden=true])')) {
    if (!node.checkVisibility({ visibilityProperty: true }) || node.closest('.skip, .sr')) continue
    const box = (node.type === 'checkbox' ? node.closest('label') ?? node : node).getBoundingClientRect()
    // 24 pixels is the rule of WCAG 2.2; links inside a text are exempt. What is pressed most is 40 or more.
    const least = node.matches('button, input') ? 36 : 24, isInText = node.matches('a') && getComputedStyle(node).display === 'inline'
    if (isTouch && !isInText && (box.height < least - .5 || box.width < 24)) found.push(`${name(node)} is ${Math.round(box.width)} by ${Math.round(box.height)}`)
    if (node.matches('button') && (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1)) found.push(`${name(node)} is cut off`)
    if (isTouch && node.matches('input:not([type=checkbox], [type=radio], [type=range])') && parseFloat(getComputedStyle(node).fontSize) < 16) found.push(`${name(node)} makes an iPhone zoom in`)
  }
  for (const node of document.querySelectorAll('ul, ol')) if (node.checkVisibility() && getComputedStyle(node).listStyleType === 'none' && node.getAttribute('role') !== 'list') found.push(`VoiceOver doesn't call ${node.id || node.className || 'this'} a list`)
  return [...new Set(found)]
}

/** Runs in the page: whether the focused element can be seen, and who it is. */
function focus() {
  const node = document.activeElement
  if (!node || node === document.body || node === document.documentElement) return null
  const all = window.tabStops ??= new Map(), key = all.get(node) ?? all.size
  all.set(node, key)
  const box = node.getBoundingClientRect(), style = getComputedStyle(node), ring = node.closest('.line div') ?? node
  const at = [box.left + box.width / 2, box.top + Math.min(box.height / 2, 20)], top = document.elementFromPoint(...at)
  return { key, name: node.ariaLabel || node.labels?.[0]?.textContent || node.textContent.trim().slice(0, 50) || node.id, isSeen: Boolean(top) && (node.contains(top) || top.contains(node) || Boolean(top.closest('label')?.contains(node))),
    isMarked: [node, ring].some(n => getComputedStyle(n).outlineStyle !== 'none' && parseFloat(getComputedStyle(n).outlineWidth) >= 2) || node.id === 'main' || node.id === 'title', outline: style.outline }
}

async function main() {
  const port = await mock.start(0), origin = `http://127.0.0.1:${port}`
  mock.headers = { 'Content-Security-Policy': CSP }
  mock.accounts = { code: CODE, people: {}, email: null, sessions: [] }
  mock.videos['ai-agents'][0].title = 'How agents plan: <img src=x onerror="window.hacked=1"> & a long title about everything that can go wrong'
  const browser = await playwright[NAME].launch()
  const context = await browser.newContext({ viewport: { width: 390, height: 760 }, hasTouch: true, reducedMotion: 'reduce', ...(NAME !== 'firefox' && { isMobile: true }) })
  await context.route(/^https:\/\//, route => route.abort())
  context.setDefaultTimeout(8000)
  const page = await context.newPage()
  page.on('pageerror', error => wrong.push('error on the page: ' + error))
  page.on('console', m => { if (!SHOTS && /Content Security|Content-Security|Uncaught/.test(m.text())) wrong.push('console: ' + m.text()) })

  /** One screen, in every size and both themes. */
  async function look(screen, sizes = Object.keys(SIZES)) {
    if (ONLY && !ONLY.split(',').includes(screen)) return
    for (const size of sizes) {
      const [width, height] = SIZES[size]
      await page.setViewportSize({ width, height })
      await page.waitForTimeout(60)
      for (const text of await page.evaluate(measure, size !== 'desktop')) check(false, `${screen}, ${size}`, text)
      if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${NAME}-${screen}-${size}.png`) })
      if (!['phone', 'desktop'].includes(size)) continue
      for (const colorScheme of size === 'phone' ? ['light', 'dark'] : ['light']) {
        await page.emulateMedia({ colorScheme })
        await page.evaluate(AXE)
        const { violations } = await page.evaluate(() => window.axe.run(document, { resultTypes: ['violations'] }))
        for (const v of violations) check(false, `${screen}, ${size}, ${colorScheme}`, `${v.id} (${v.help}): ${v.nodes.slice(0, 3).map(n => n.target + ' ' + (n.any[0]?.message ?? n.all[0]?.message ?? n.none[0]?.message ?? '')).join(' | ')}`)
      }
      await page.emulateMedia({ colorScheme: 'light' })
    }
    await page.setViewportSize({ width: 390, height: 760 })
    await tabThrough(screen)
  }

  /** Tab from the top: everything that can be pressed gets focus once, in sight and marked. */
  async function tabThrough(screen) {
    await page.evaluate(() => { scrollTo(0, 0); window.tabStops = new Map() })
    const wanted = await page.evaluate(() => [...document.querySelectorAll('button:not(:disabled), input:not([type=radio], :disabled), a[href], summary')].filter(n => n.tabIndex >= 0 && n.checkVisibility({ visibilityProperty: true })).length)
    const seen = new Set([-1])
    await page.evaluate(() => { const first = document.querySelector('button, input, a[href]'); first.focus(); window.tabStops.set(first, -1) })
    for (let i = 0; i < Math.min(wanted, 60) + 3; i++) {
      await page.keyboard.press(NAME === 'webkit' ? 'Alt+Tab' : 'Tab')      // in Safari, plain Tab skips links unless a setting is on
      const now = await page.evaluate(focus)
      if (!now) break
      if (seen.has(now.key)) break
      seen.add(now.key)
      check(now.isSeen, `${screen}, keyboard`, `"${now.name}" is under something or out of sight when it has focus`)
      check(now.isMarked, `${screen}, keyboard`, `"${now.name}" shows no focus (${now.outline})`)
    }
    check(seen.size >= Math.min(wanted, 60), `${screen}, keyboard`, `only ${seen.size} of ${wanted} can be reached`)
  }

  const button = (name, root = page) => root.getByRole('button', { name, exact: typeof name === 'string' })
  const go = async view => { await page.evaluate(view => show(view), view); await page.locator('#view > :not(.loading):visible').first().waitFor() }

  // Signing in
  await page.goto(origin)
  await page.getByLabel('Email').waitFor()
  await look('sign-in')
  await page.getByLabel('Email').fill('ann@')
  await button('Send code').tap()
  await look('sign-in-wrong', ['small', 'phone'])
  await page.getByLabel('Email').fill(ANN)
  await button('Send code').tap()
  await page.getByLabel('Code from the email').waitFor()
  await look('code')
  await page.getByLabel('Code from the email').fill('00000000')
  await page.keyboard.press('Enter')
  await page.getByText('That is not the code').waitFor()
  await page.getByLabel('Code from the email').fill(CODE)
  await page.keyboard.press('Enter')
  await page.getByText('Before you start').waitFor()
  await look('terms')
  await page.getByLabel('I am 18 or older').check()
  await page.getByLabel('I agree to the').check()
  await button('Continue').tap()

  // The app
  await page.locator('.pick').first().waitFor()
  await look('first-topics')
  for (const name of [/^AI agents/, /^Type design/]) await button(name).tap()
  await page.locator('#done').tap()
  await page.locator('.grid.rest').waitFor()
  await look('feed')
  const [first, second, third] = await page.locator('.grid h2').allTextContents()
  await button('More: ' + second).tap()
  await page.locator('.menu:visible').waitFor()
  await look('menu', ['small', 'phone'])
  if (await page.locator('.menu:visible').count() === 0) await button('More: ' + second).tap()
  await page.keyboard.press('Escape')
  await page.locator('.menu:visible').waitFor({ state: 'detached' }).catch(() => check(false, 'menu', 'Escape does not close a menu that was opened with a finger'))
  await button('Save: ' + first).tap()
  await button('Good: ' + third).tap()
  await button('Not for me: ' + second).tap()
  await look('hidden', ['phone'])
  await page.evaluate(() => say('How was it? A video with a rather long title about something', { stay: true, actions: [['Good', () => {}], ['Not for me', () => {}], ['Not finished', () => {}]] }))
  await look('question', ['small', 'phone', 'sideways'])
  for (const view of ['comedy', 'tonight', 'saved', 'topics', 'test', 'learn', 'account', 'taste']) {
    await go(view)
    await page.waitForTimeout(300)
    await look(view)
  }
  await go('learn')
  await button(/^Type design/).tap()
  await page.locator('.steps').waitFor()
  await look('path')
  await go('ask')
  await look('ask')
  await page.locator('#request').fill('35 minutes, funny')
  await page.keyboard.press('Enter')
  await page.locator('.three').waitFor()
  await look('ask-answer')
  await go('find')
  await page.getByLabel('Search all videos').fill('worked')
  await page.locator('.moments').waitFor()
  await look('find')
  await go('test')
  await button('Compilers').tap()
  await page.locator('.finish').waitFor()
  await look('questions')
  await go('account')
  await button('Delete my account').tap()
  await look('delete', ['small', 'phone'])
  for (const file of ['legal/terms', 'legal/privacy', 'legal/cookies', 'legal/copyright', ...(fs.existsSync(path.join(__dirname, '..', 'hosted', 'about')) ? ['about'] : [])]) {
    assert.equal((await page.goto(`${origin}/${file}.html`)).status(), 200, file)
    await look(file.replace('/', '-'))
  }
  await browser.close()
}

main().catch(error => wrong.push(String(error.stack))).finally(() => {
  // The same thing in several sizes is one line.
  const places = new Map()
  for (const text of wrong) { const [, where, what] = text.match(/^(.*?): (.*)$/s), key = what.replace(/talk number \d+|example \d+/g, '…'); places.set(key, new Set([...places.get(key) ?? [], where])) }
  const lines = [...places].map(([what, where]) => `${what}\n    ${[...where].join('; ')}`)
  console.log(wrong.length ? lines.join('\n') + `\n\n${NAME}: ${lines.length} problems.` : `${NAME}: every screen is fine.`)
  process.exit(wrong.length ? 1 : 0)
})
