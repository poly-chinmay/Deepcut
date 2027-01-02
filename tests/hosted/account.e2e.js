// The browser's half of test_accounts_page.py: node account.e2e.js <origin> <folder with the codes>. SHOTS=folder saves screenshots, BROWSER=firefox or webkit uses another browser.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
let playwright
try { playwright = require('playwright') } catch { playwright = require('/opt/node-tools/node_modules/playwright') }

const [origin, folder] = process.argv.slice(2), SHOTS = process.env.SHOTS
const ANN = 'ann@example.com', BOB = 'bob@example.com'
const until = async (check, what) => { for (let i = 0; i < 100; i++) { if (await check()) return; await new Promise(done => setTimeout(done, 100)) } assert.fail('Timed out: ' + what) }
/** The test's other half has the database. */
const ask = async name => { fs.writeFileSync(path.join(folder, name), ''); await until(() => !fs.existsSync(path.join(folder, name)), name) }
const code = async email => { const file = path.join(folder, email); await until(() => fs.existsSync(file) && fs.readFileSync(file, 'utf8').length === 8, 'a code'); const text = fs.readFileSync(file, 'utf8'); fs.unlinkSync(file); return text }

async function main() {
  const browser = await playwright[process.env.BROWSER ?? 'chromium'].launch(), problems = []
  const open = async (options = {}) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, ignoreHTTPSErrors: true, ...options })
    await context.route('https://i.ytimg.com/**', route => route.abort())
    // Safari's engine reports a request that a reload cut off in this way, even one to the page's own address
    context.on('weberror', e => { const text = e.error().message; if (!(process.env.BROWSER === 'webkit' && text.includes(new URL(origin).host + '/api/') && text.endsWith('due to access control checks.'))) problems.push(text) })
    context.on('console', m => { if (/Content Security|Uncaught/.test(m.text())) problems.push(m.text()) })
    context.setDefaultTimeout(8000)
    const page = await context.newPage()
    await page.goto(origin)
    return page
  }
  const title = (page, text) => page.getByRole('heading', { level: 1, name: text }).waitFor()
  const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + '.png'), fullPage: true }) }
  const agree = async page => {
    await title(page, 'Before you start')
    await page.getByRole('button', { name: 'Continue' }).click()
    assert.match(await page.getByRole('alert').textContent(), /first two/)
    await page.getByLabel('I am 18 or older').check()
    await shot(page, 'terms')
    await page.getByLabel('I agree to the').check()
    await page.getByRole('button', { name: 'Continue' }).click()
  }
  const enter = async (page, email, isNew) => {
    await page.getByLabel('Email').fill(email)
    await page.keyboard.press('Enter')
    await page.getByLabel('Code from the email').fill(await code(email))
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    if (isNew) await agree(page)
  }
  const step = async (name, run) => { try { await run() } catch (error) { console.log('FAIL ' + name); throw error } console.log('ok   ' + name) }

  const page = await open()
  await step('signed out, only the sign-in screen is there', async () => {
    await title(page, 'Sign in to Deepcut')
    for (const id of ['nav', 'account', 'offline', 'go', 'library', 'lanes']) assert.equal(await page.locator('#' + id).isVisible(), false, id)
    await page.getByLabel('Email').fill('ann@')
    await page.getByRole('button', { name: 'Send code' }).click()
    assert.match(await page.getByRole('alert').textContent(), /Type an email address/)
    const links = await page.locator('.legal a').evaluateAll(all => all.map(a => a.href))
    assert.equal(links.length, 4)
    for (const link of links) assert.equal((await page.request.get(link)).status(), 200, link)
    await shot(page, 'sign-in')
    await page.getByRole('link', { name: 'What Deepcut does' }).click()
    await title(page, 'Long, useful videos that few people have seen')
    for (const width of [1280, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 800 })
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the about page is too wide at ' + width)
      await shot(page, 'about-' + width)
    }
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.getByRole('link', { name: 'Sign in' }).click()
    await title(page, 'Sign in to Deepcut')
  })
  await step('a wrong code is explained, the right one opens the topics', async () => {
    await page.getByLabel('Email').fill(ANN)
    await page.getByRole('button', { name: 'Send code' }).click()
    const right = await code(ANN)
    await page.getByLabel('Code from the email').fill(right === '00000000' ? '00000001' : '00000000')
    await page.keyboard.press('Enter')
    await until(async () => /not the code/.test(await page.getByRole('alert').textContent()), 'the reason')
    await shot(page, 'code')
    await page.getByLabel('Code from the email').fill(right.slice(0, 4) + ' ' + right.slice(4))
    await page.keyboard.press('Enter')
    await agree(page)
    await title(page, 'What do you want to go deep on?')
    assert.equal(await page.evaluate(() => document.cookie), '')
  })
  await step('someone new is welcomed once', async () => {
    await page.getByText('Welcome to Deepcut.').waitFor()
    await shot(page, 'welcome-topics')
    await page.locator('.pick').first().click()
    await page.locator('#done').click()
    await page.getByRole('heading', { name: 'Three things to know' }).waitFor()
    await page.reload()
    await page.getByRole('heading', { name: 'Three things to know' }).waitFor()
    await shot(page, 'welcome')
    await page.setViewportSize({ width: 390, height: 800 })
    await shot(page, 'welcome-phone')
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.getByRole('button', { name: 'Got it' }).click()
    await page.reload()
    await page.locator('article').first().waitFor()
    assert.equal(await page.locator('.hello').count(), 0)
  })
  await step('the app works as before', async () => {
    await page.getByRole('button', { name: /^Good/ }).first().click()
    await until(() => page.evaluate(() => !outbox().length), 'sending')
    for (const width of [900, 1100, 1340, 390]) {
      await page.setViewportSize({ width, height: 800 })
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'too wide at ' + width)
      const [a, b] = await page.evaluate(() => ['account', 'nav'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom] }))
      assert.ok(a[1] <= width && (b[1] <= a[0] + 1 || b[2] >= a[3]), `the account button is under the menu at ${width}: ${a} ${b}`)
      assert.ok(await page.evaluate(() => [...document.querySelectorAll('#nav button')].every(b => b.scrollWidth <= b.clientWidth)), 'the menu is squeezed at ' + width)
      await shot(page, 'feed-' + width)
    }
    await page.setViewportSize({ width: 1280, height: 800 })
  })
  await step('after a few ratings someone is asked for taste tests, until they say no', async () => {
    const asked = page.getByRole('heading', { name: 'Whose picks do you like more?' })
    assert.equal(await asked.count(), 0, 'not before they looked around')
    for (let n = await page.evaluate(() => Object.keys(state.actions.ratings).length); n < 3; n++) await page.getByRole('button', { name: /^Good/, pressed: false }).first().click()
    await until(() => page.evaluate(() => !outbox().length), 'sending')
    await page.reload()
    await until(() => page.evaluate(() => tests.done === 0), 'how many were done')
    await page.reload()
    await asked.waitFor()
    await shot(page, 'asked')
    await page.setViewportSize({ width: 390, height: 800 })
    await shot(page, 'asked-phone')
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.evaluate(() => { tests.done = 1; draw() })
    await page.getByRole('heading', { name: '1 of 4 taste tests done' }).waitFor()
    await page.evaluate(() => { tests.done = 4; draw() })
    assert.equal(await page.locator('.hello').count(), 0, 'four are enough')
    await page.evaluate(() => { tests.done = 0; draw() })
    await page.getByRole('button', { name: 'Take a taste test' }).click()
    await title(page, 'Taste test')
    await page.getByRole('button', { name: 'Feed' }).first().click()
    await page.getByRole('button', { name: 'No thanks' }).click()
    await page.reload()
    await page.locator('article').first().waitFor()
    await page.evaluate(() => { tests.done = 0; draw() })
    assert.equal(await page.locator('.hello').count(), 0, 'never again after a no')
  })

  const phone = await open({ viewport: { width: 390, height: 800 } })
  await step('other devices are listed and signed out', async () => {
    await shot(phone, 'sign-in-phone')
    await enter(phone, ANN)
    await phone.locator('article').first().waitFor()
    assert.equal(await phone.getByRole('heading', { name: 'Three things to know' }).count(), 0)          // not new, only on another device
    await page.getByRole('button', { name: 'Account' }).click()
    await page.getByRole('heading', { name: ANN }).waitFor()
    assert.equal(await page.locator('#devices li').count(), 2)
    await shot(page, 'account')
    await phone.getByRole('button', { name: 'Account' }).click()
    await phone.getByRole('heading', { name: ANN }).waitFor()
    await shot(phone, 'account-phone')
    await page.locator('#devices button').click()
    await until(async () => await page.locator('#devices li').count() === 1, 'the row to go')
    await phone.evaluate(() => connect())
    await title(phone, 'Sign in to Deepcut')
  })

  await step('a change made after the session ended is kept and sent after signing in again', async () => {
    await page.getByRole('button', { name: 'Feed', exact: true }).click()
    await page.locator('article').first().waitFor()
    await ask('end-all')
    await page.getByRole('button', { name: /^Good/ }).nth(1).click()
    await title(page, 'Sign in to Deepcut')
    assert.equal(await page.evaluate(() => outbox().length), 1)
    assert.equal(await page.getByLabel('Email').inputValue(), ANN)
    await enter(page, ANN)
    await page.locator('article').first().waitFor()
    await until(() => page.evaluate(() => state.live && !outbox().length), 'sending')
    assert.equal(await page.evaluate(async () => Object.keys((await api.state()).actions.ratings).length), 2)
  })
  await step('someone else in the same browser gets nothing of the one before, in any tab', async () => {
    const tab = await page.context().newPage()
    await tab.goto(origin)
    await tab.locator('article').first().waitFor()
    await ask('end-all')
    await page.getByRole('button', { name: /^Good/ }).nth(2).click()
    await title(page, 'Sign in to Deepcut')
    await enter(page, BOB, true)
    await title(page, 'What do you want to go deep on?')
    await title(tab, 'What do you want to go deep on?')
    for (const p of [page, tab]) assert.deepEqual(await p.evaluate(async () => [outbox().length, Object.keys((await api.state()).actions.ratings).length, state.account]), [0, 0, BOB])
    await tab.close()
  })
  await step('the account can be reached before anything is picked, and signing out forgets everything', async () => {
    await page.getByRole('button', { name: 'Account' }).click()
    await page.getByRole('button', { name: 'Sign out', exact: true }).first().click()
    await page.getByText('You are signed out').waitFor()
    assert.deepEqual(await page.evaluate(() => Object.keys(localStorage)), [])
  })
  await step('deleting asks for a new code when the sign-in is old, and for the email', async () => {
    await enter(page, ANN)
    await page.locator('article').first().waitFor()
    await ask('make-old')
    await page.getByRole('button', { name: 'Account' }).click()
    await page.getByRole('button', { name: 'Delete my account' }).click()
    await page.getByRole('button', { name: 'Send code' }).click()
    await page.getByLabel('Code from the email').fill(await code(ANN))
    await page.getByRole('button', { name: 'Continue' }).click()
    await page.getByLabel(`Type ${ANN}`).fill(BOB)
    await page.getByRole('button', { name: 'Delete everything' }).click()
    assert.match(await page.getByRole('alert').textContent(), /not the email/)
    await shot(page, 'delete')
    await page.getByLabel(`Type ${ANN}`).fill(ANN)
    await page.getByRole('button', { name: 'Delete everything' }).click()
    await page.getByText('everything in it are deleted').waitFor()
    assert.deepEqual(await page.evaluate(() => Object.keys(localStorage)), [])
  })
  await browser.close()
  assert.deepEqual(problems, [])
}
main().catch(error => { console.error(error); process.exit(1) })
