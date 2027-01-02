// Accounts, only for the hosted version: signing in with an emailed code, one's devices, one's data, and deleting it all.
// The local server and the demo have no accounts, so there nothing of this is ever shown.

ICONS.account = [['circle', { cx: '12', cy: '8', r: '5' }], ['path', { d: 'M20 21a8 8 0 0 0-16 0' }]]      // Lucide, as in icons.js

state.account = null       // the email of who is signed in
state.out = false          // the server has accounts, and nobody is signed in here
const isHosted = () => !api.demo && Boolean(state.account || state.out || location.protocol === 'https:')

const accountApi = {
  get: () => call('GET', 'account'),
  sendCode: email => call('POST', 'account/code', { email }),
  signIn: (email, code, agreed, helps) => call('POST', 'account/session', { email, code, agreed, helps }),      // agreed: the version of the terms, or left out
  signOut: id => call('DELETE', id ? 'account/sessions/' + encodeURIComponent(id) : 'account/session'),
  help: on => call(on ? 'POST' : 'DELETE', 'account/helping'),
  delete: email => call('DELETE', 'account', { email }),
}

// Who this browser belongs to. What it remembers, and the changes it still has to send, are one person's.

const isText = v => typeof v === 'string'
const isSame = (a, b) => a?.toLowerCase() === b?.toLowerCase()
const recallAccount = () => { state.account = api.demo ? null : store.get('account', isText, null) }

/** Takes everything of the last person out of this browser. */
function forgetPerson() {
  for (const key of store.keys('')) store.remove(key)
  state.account = null
}
/** Starts the page again, so nothing of the last person stays in memory. Other tabs do the same when they see the change. */
function startAgain(said) {
  try { history.replaceState(said ? { said } : {}, '') } catch {}
  location.reload()
}

/** The server said who is signed in. False: it is someone else than this browser thought, and the page starts again. */
function meet(account) {
  const email = isText(account?.email) ? account.email : null
  const isOther = state.account && email && !isSame(email, state.account)
  if (isOther) forgetPerson()
  if (email) store.set('account', email)
  if (isOther || state.out) { startAgain(); return false }
  state.account = email
  return true
}

/** The server wants a sign-in. What was changed here until then stays, and is sent after signing in again. */
function signedOut() {
  if (state.out) return
  state.out = true
  say('')
  draw()
  planPoll()
}

addEventListener('storage', event => { if (event.key === 'deepcut.account' && !isSame(event.newValue, event.oldValue)) location.reload() })

// Small parts

let styled
/** Only who needs this screen loads its looks. */
const style = () => styled ??= new Promise(done => document.head.append(h('link', { rel: 'stylesheet', href: 'account.css', onload: done, onerror: done })))

/** A field whose button says what went wrong right below it. check gives a sentence when the text can't be right. */
function askFor({ id, label, name, check, run, ...attrs }) {
  const wrong = h('p', { class: 'wrong', id: id + '-wrong', role: 'alert' })
  const input = h('input', { id, spellcheck: 'false', autocapitalize: 'off', 'aria-describedby': wrong.id, ...attrs })
  let isBusy = false
  const tell = text => { wrong.textContent = text; input.toggleAttribute('aria-invalid', Boolean(text)); if (text) input.focus() }
  const go = async () => {
    if (isBusy) return
    const problem = check(input.value.trim())
    if (problem) return tell(problem)
    isBusy = true
    press.setAttribute('aria-disabled', 'true')
    tell('')
    try { await run(input.value.trim()) } catch (error) { tell(wordsFor(error)) } finally { isBusy = false; press.removeAttribute('aria-disabled') }
  }
  const node = h('div', { class: 'account-field' }, field(label, name, go, input), wrong)
  const press = node.querySelector('button')
  return node
}
const wordsFor = error => error.offline ? 'Deepcut can’t be reached. Check your internet and try again.' : error.message

const isEmail = text => text.length <= 254 && /^[\w.!#$%&'*+/=?^`{|}~-]{1,64}@([a-z\d]([a-z\d-]{0,61}[a-z\d])?\.)+[a-z\d]([a-z\d-]{0,61}[a-z\d])?$/i.test(text)
const emailField = (run, value = '') => askFor({ id: 'email', type: 'email', label: 'Email', name: 'Send code', autocomplete: 'email', value, check: text => isEmail(text) ? '' : 'Type an email address, such as name@example.com.', run })

/** The second half of signing in. */
function codeField(email, name, then) {
  const plain = text => text.replace(/[\s-]/g, '')
  return askFor({ id: 'code', label: 'Code from the email', name, inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: 12,
    check: text => /^[0-9]{8}$/.test(plain(text)) ? '' : 'The code has 8 digits.',
    run: async code => {
      if (!isSame(email, state.account)) forgetPerson()          // before the cookie changes, so no tab can send one person's changes as another
      const enter = async (agreed, helps) => {
        const { account } = await accountApi.signIn(email, plain(code), agreed, helps)
        store.set('account', account.email)
        then()
      }
      try { await enter() } catch (error) {
        if (error.status !== 409 || error.data?.needs !== 'terms') throw error
        askTerms(enter, error.data.version)
      }
    } })
}

/** The code was right, but this person is new, or the terms are. Nothing is made before they agree. */
function askTerms(enter, version) {
  const tick = (id, ...words) => h('label', { class: 'tick' }, h('input', { type: 'checkbox', id }), h('span', {}, words))
  const adult = tick('adult', 'I am 18 or older'), agree = tick('agree', 'I agree to the ', legalPage('terms', 'terms'), ', and to Deepcut using my data as the ', legalPage('privacy page', 'privacy'), ' says')
  const helps = tick('helps', 'Let Deepcut learn from my ratings and taste tests, to choose better videos for everyone. Optional. Nobody else sees what you rated, and you can turn it off any time under Your account')
  const wrong = h('p', { class: 'wrong', role: 'alert' })
  const go = button('Continue', async () => {
    const missing = [adult, agree].map(label => label.querySelector('input')).find(input => !input.checked)
    if (missing) { wrong.textContent = 'Deepcut needs the first two to go on.'; return missing.focus() }
    go.disabled = true
    wrong.textContent = ''
    try { await enter(version, helps.querySelector('input').checked) } catch (error) { go.disabled = false; wrong.textContent = wordsFor(error) }
  }, { class: 'solid' })
  $('title').textContent = 'Before you start'
  $('view').replaceChildren(h('p', { class: 'intro' }, 'The code is right. You can take your agreement back at any time by deleting your account.'),
    h('div', { class: 'terms' }, adult, agree, helps, wrong, go, button('Stop here', () => screens.signin.draw(), { class: 'plain' })))
  adult.querySelector('input').focus()
}

/** Sends one more code, at most once in half a minute. */
function againButton(email) {
  const node = button('Send a new code', async () => {
    node.disabled = true
    try { await accountApi.sendCode(email); const kept = waiting.get(); if (kept) waiting.set(email, kept.onlyInvited); say('A new code is on its way. Only the newest one works.') } catch (error) { say(wordsFor(error), { stay: true }) }
    setTimeout(() => { node.disabled = false }, 30000)
  })
  return node
}

/** In a new tab, so a code that is being typed stays. */
const legalPage = (name, file) => h('a', { href: `/legal/${file}.html`, target: '_blank', rel: 'noopener' }, name)
const legalLinks = () => h('p', { class: 'legal' }, legalPage('Terms', 'terms'), legalPage('Privacy', 'privacy'), legalPage('Cookies', 'cookies'), legalPage('Copyright', 'copyright'))

// Signing in

/** The email that a code is on its way to. Phones throw a tab away while someone looks for the code in their mail, and then the page starts again. */
const waiting = {
  get() { try { const kept = JSON.parse(sessionStorage['deepcut.waiting']); return Date.now() - kept.at < 10 * 60e3 && isEmail(kept.email) ? kept : null } catch { return null } },
  set(email, onlyInvited) { try { sessionStorage['deepcut.waiting'] = JSON.stringify({ ...this.get(), email, onlyInvited, at: Date.now() }) } catch {} },
  end() { try { sessionStorage.removeItem('deepcut.waiting') } catch {} },
}

screens.signin = {
  name: 'Sign in',
  draw() {
    $('title').textContent = 'Sign in to Deepcut'
    $('view').replaceChildren(loading('One moment.'))
    style().then(() => { if (state.view !== 'signin') return; const kept = waiting.get(); kept ? this.askCode(kept.email, kept.onlyInvited ?? kept.isInvited) : this.askEmail(state.account ?? '') })
  },
  askEmail(email, isBack) {
    const said = place.get().said
    $('view').replaceChildren(
      said ? h('p', { class: 'said', role: 'status' }, said) : '',
      h('p', { class: 'intro' }, state.account ? 'You were signed out because it has been a while. What you did here is kept and sent after you sign in.' : 'Small, lasting videos on the topics you pick. There is no password: we email you a code. If you are new, this also makes your account. ', state.account ? '' : h('a', { href: '/about.html' }, 'What Deepcut does'), state.account ? '' : ' ', state.account ? '' : h('a', { href: '/early' }, 'Ask for early access')),
      emailField(async text => { const { invited_only } = await accountApi.sendCode(text); waiting.set(text, invited_only); this.askCode(text, invited_only) }, email),
      h('p', { class: 'promise' }, 'Deepcut keeps your email and what you pick, rate and watch here, and uses it to choose videos for you. It also counts how many people come back each week, as a total without names. You can download all of it or delete it at any time. The only cookies are the ones that keep you signed in.'), legalLinks())
    if (isBack) $('email').focus()
  },
  askCode(email, onlyInvited) {
    $('title').textContent = 'Sign in to Deepcut'
    $('view').replaceChildren(h('p', { class: 'intro' }, onlyInvited ? 'Deepcut is only open to invited people for now. If you are one, a code is on its way to ' : 'We sent a code to ', h('b', {}, email), '. It works for 10 minutes, in this browser. If it does not come, look in your spam folder.'),
      codeField(email, 'Sign in', () => { waiting.end(); startAgain() }),
      h('p', { class: 'choices' }, againButton(email), button('Use another email', () => { waiting.end(); this.askEmail(email, true) }, { class: 'plain' })))
    $('code').focus()
  },
}

// The account

const FRESH = 9 * 60      // seconds. The server asks for a sign-in younger than 10 minutes before it deletes an account
const day = at => new Date(at * 1000).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' })

screens.account = {
  name: 'Account',
  async draw() {
    $('title').textContent = 'Account'
    $('view').replaceChildren(loading('Getting your account.'))
    let account
    try { [account] = await Promise.all([accountApi.get(), style()]) } catch (error) {
      if (state.view === 'account') $('view').replaceChildren(problem(error, () => this.draw()))
      return
    }
    if (state.view !== 'account') return
    $('view').replaceChildren(mePart(account), devicesPart(account), dataPart(), helpPart(account), deletePart(account), legalLinks())
  },
}

function mePart({ email, created_at }) {
  const out = button('Sign out', async () => {
    out.disabled = true
    try {
      await send()                       // what was done here is kept before this browser forgets it
      await accountApi.signOut()
    } catch (error) { if (error.status !== 401) { out.disabled = false; return failed(error, true) } }
    forgetPerson()
    startAgain('You are signed out, and this browser has forgotten everything about you.')
  }, { class: 'solid' })
  return part(email, `Your account since ${day(created_at)}.`, h('p', {}, out))
}

function devicesPart({ sessions }) {
  const others = new Map()
  const signOut = async id => { await accountApi.signOut(id).catch(error => { if (error.status !== 404) throw error }); others.get(id)?.remove(); others.delete(id); if (others.size < 2) all.remove() }
  const row = s => {
    const press = !s.current && button('Sign out', async () => {
      press.disabled = true
      try { await signOut(s.id); say(`Signed out ${s.device}.`); $('devices').focus() } catch (error) { press.disabled = false; failed(error, true) }
    }, { 'aria-label': `Sign out ${s.device}` })
    const node = h('li', {}, h('p', {}, h('span', {}, s.device), h('small', {}, s.current ? 'This browser' : `Last used ${when(s.seen_at)}`, `, signed in since ${day(s.started_at)}`)), press)
    if (!s.current) others.set(s.id, node)
    return node
  }
  const rows = h('ul', { class: 'rows', id: 'devices', tabindex: '-1', 'aria-label': 'Devices' }, sessions.map(row))
  const all = button('Sign out everywhere else', async () => {
    all.disabled = true
    try { for (const id of [...others.keys()]) await signOut(id); say('Signed out everywhere else.'); rows.focus() } catch (error) { all.disabled = false; failed(error, true) }
  })
  return part('Where you are signed in', 'If you don’t know one of these, sign it out. A device that isn’t used for 30 days is signed out by itself.', rows, others.size > 1 && all)
}

function dataPart() {
  const link = h('a', { download: 'deepcut-export.json' }, 'Download everything Deepcut knows about you')
  api.exportLink().then(href => { link.href = href })
  return part('Your data', 'Your email, and what you picked, rated, saved, watched and were shown. Nobody else sees it. It chooses your videos, and your visits count once a week in a total without names. The pictures come from YouTube, which can see that your browser asks for them.', h('p', { class: 'export' }, link))
}

function helpPart({ helps_since }) {
  let isOn = Boolean(helps_since)
  const words = () => isOn ? 'Stop using my ratings' : 'Let my ratings help'
  const press = button(words(), async () => {
    press.disabled = true
    try { await accountApi.help(!isOn); isOn = !isOn; press.textContent = words(); say(isOn ? 'Thank you. Your ratings help from now on.' : 'Your ratings are yours alone again.') } catch (error) { failed(error, true) }
    press.disabled = false
    press.focus()
  })
  return part('Helping everyone’s picks', 'If you say yes, Deepcut learns from your ratings and taste tests, to choose better videos for everyone. Nobody else sees what you rated, and Deepcut works the same if you say no.', h('p', {}, press))
}

function deletePart({ email, sessions }) {
  const body = h('div', { class: 'delete' })
  const stop = () => button('Keep my account', () => { start(); body.querySelector('button').focus() }, { class: 'plain' })
  const start = () => body.replaceChildren(button('Delete my account', () => isFresh() ? askLast() : askAgain()))
  let since = sessions.find(s => s.current)?.started_at ?? 0
  const isFresh = () => Date.now() / 1000 - since < FRESH
  const askAgain = () => {
    const press = button('Send code', async () => {
      press.disabled = true
      try { await accountApi.sendCode(email) } catch (error) { press.disabled = false; return failed(error, true) }
      body.replaceChildren(h('p', { class: 'about' }, `We sent a code to ${email}.`), codeField(email, 'Continue', () => { since = Date.now() / 1000; askLast() }), stop())
      $('code').focus()
    }, { class: 'solid' })
    body.replaceChildren(h('p', { class: 'about' }, 'First we check that it is you, with a code by email.'), h('p', { class: 'choices' }, press, stop()))
    press.focus()
  }
  const askLast = () => {
    body.replaceChildren(askFor({ id: 'really', label: `Type ${email} to delete everything`, name: 'Delete everything', autocomplete: 'off', check: text => isSame(text, email) ? '' : 'That is not the email of this account.',
      run: async text => {
        await accountApi.delete(text)
        forgetPerson()
        startAgain('Your account and everything in it are deleted.')
      } }), stop())
    $('really').focus()
  }
  start()
  return part('Delete your account', 'This deletes your email, ratings, saved videos and everything else at once. It also takes back your agreement to the terms. Nobody can bring it back. Copies in backups are gone after 15 days at most.', body)
}

// In the header

$('account').append(icon('account'), h('span', { class: 'sr' }, 'Account'))
$('account').addEventListener('click', () => show('account'))
function drawAccount() {
  $('account').hidden = !state.account || state.out
  if (!$('account').hidden) style()
  if (state.view === 'account') $('account').setAttribute('aria-current', 'page')
  else $('account').removeAttribute('aria-current')
  if (!isHosted()) return
  $('offline').querySelector('h2').textContent = 'Deepcut can’t be reached'
  $('offline').querySelector('p').textContent = 'Check your internet. This page connects by itself.'
  $('offline').querySelector('div').hidden = true
}
