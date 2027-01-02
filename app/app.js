// The page itself: which screen is open, the header, and the message bar.

// Messages

let noteTimer, onNoteClose
/** Shows a message with up to three actions. Problems and questions stay until closed; the rest leaves by itself. */
function say(text, { stay = false, actions = [], onclose } = {}) {
  clearTimeout(noteTimer)
  onNoteClose = onclose
  const hadFocus = $('bar').contains(document.activeElement)
  $('note').textContent = noEmoji(text)
  $('note-acts').replaceChildren(...actions.map(([label, run]) => button(label, () => { say(''); run() })))
  // Only hidden from sight: screen readers need the message area to exist before its text changes.
  $('bar').classList.toggle('sr', !text)
  $('close-note').hidden = !text
  if (hadFocus && !text) $('title').focus({ preventScroll: true })
  if (text && !stay) noteTimer = setTimeout(() => { if (!$('bar').contains(document.activeElement)) say('') }, 8000)
}

/** asked: the user pressed a button for this, so say that nothing came of it. The header can be out of sight. */
function failed(error, asked) {
  if (error.status === 401) return signedOut()
  if (error.wait && !asked) {
    if (state.live === null) say(error.message)          // nothing to look at yet
    return rest(error.wait)
  }
  if (!error.offline) { console.warn(error); return say(error.message || 'Something went wrong on this page.', { stay: true }) }
  const isNews = state.live !== false
  Object.assign(state, { live: false, collector: null })
  drawSide()
  if (isNews) screens[state.view].update?.()
  planPoll()
  if (asked) say(isHosted() ? 'Deepcut can’t be reached, so that did not work. Try again in a moment.' : 'The server is off, so that did not work. Start it and try again.', { stay: true })
}

const loading = text => h('p', { class: 'loading', role: 'status' }, text)

/** Takes the place of a screen whose answer did not come. */
function problem(error, again) {
  if (error.status === 401) { setTimeout(signedOut); return loading('One moment.') }      // after the caller has put this on the page
  if (!error.offline) return emptyState('That did not work.', error.message, 'Try again', again)
  failed(error)
  const node = isHosted() ? emptyState('Deepcut can’t be reached.', 'This screen fills by itself when it can.', 'Try again', again)
    : emptyState('This needs the Deepcut server.', 'Start it as shown above. This screen fills by itself then.', 'Try again', again)
  node.dataset.off = ''
  return node
}

// Screens

/** The server answers like this when collecting is turned off or can't start. */
const isOff = c => c?.state === 'idle' && !c.queued && !c.last_at && !c.searches_left && !c.pages_left
const COLLECTOR = {
  working: c => ['Getting new videos', c.message],
  resting: c => [`Resting until ${when(c.resting_until)}`, c.message || 'YouTube asked for a break. Deepcut goes on by itself.'],
  offline: c => ['No internet', c.message || 'Deepcut tries again by itself.'],
  idle: c => c.queued ? ['Done for today', c.message] : isOff(c) ? ['Collecting is off', c.message] : ['Up to date', c.last_at ? `Last looked ${when(c.last_at)}.` : ''],
}

const isFeed = () => screens[state.view] === screens.feed

/** A button for each section, right after Tonight. */
function drawSections() {
  const nav = $('nav'), shown = [...nav.querySelectorAll('[data-section]')]
  if (shown.map(node => node.dataset.view).join() === sections().map(t => t.id).join()) return
  for (const node of shown) node.remove()
  nav.querySelector('[data-view=tonight]').after(...sections().map(t => h('button', { type: 'button', 'data-view': t.id, 'data-section': '' }, icon(t.id), t.name)))
  // On a small screen the bar at the bottom has no room for them, so there they sit above the videos.
  $('lanes').replaceChildren(...[{ id: 'feed', name: 'For you' }, { id: 'tonight', name: 'Tonight' }, { id: 'learn', name: 'Learn' }, ...sections()].map(t => h('button', { type: 'button', 'data-view': t.id }, t.name)))
}

/** A bar for each of the last 7 days. A full one means the day's goal was reached. */
function drawDays({ days = [], goal = 1 }) {
  $('days').hidden = !days.some(d => d.count)
  $('days').replaceChildren(...days.map(({ day, count: n }) => {
    const date = new Date(`${day}T12:00`), said = `${date.toLocaleDateString('en', { weekday: 'long' })}: ${count(n, 'new video')}`
    const bar = h('li', { title: said, 'aria-label': said }, h('span', { 'aria-hidden': 'true' }, date.toLocaleDateString('en', { weekday: 'narrow' })))
    bar.style.setProperty('--part', Math.min(1, n / goal))
    return bar
  }))
}

function drawSide() {
  const { picks, length } = state.settings, { collector, live, counts } = state, onboarded = state.settings.onboarded && !state.out
  drawSections()
  drawAccount()
  for (const node of [...$('nav').children, ...$('lanes').children]) {
    if (node.dataset.view === state.view) node.setAttribute('aria-current', 'page')
    else node.removeAttribute('aria-current')
  }
  $('nav').hidden = !onboarded
  $('lanes').hidden = !onboarded || !(isFeed() || ['tonight', 'learn'].includes(state.view))
  for (const node of document.querySelectorAll('[data-view=tonight]')) node.toggleAttribute('data-new', !tonights())
  $('go').hidden = state.view !== 'topics' || !state.topics.length
  $('saved-count').textContent = state.actions.saved.length || ''
  $('length').hidden = !onboarded || !isFeed()
  $('length').querySelector(`[value=${length}]`).checked = true
  $('offline').hidden = live !== false
  const words = live && onboarded && !api.demo && COLLECTOR[collector?.state]?.(collector)
  $('library').hidden = !words
  if (words) {
    $('library').dataset.state = collector.state
    $('doing').textContent = words[0]
    $('doing-more').textContent = [words[1], collector.added_today ? `${count(collector.added_today, 'good new video')} today.` : ''].filter(Boolean).join(' ')
    drawDays(collector)
    $('collect').hidden = collector.state !== 'idle' || collector.by_itself || isOff(collector) || !picks.length
  }
  $('counts').textContent = live && onboarded && counts?.videos
    ? count(counts.videos, 'video') + (state.engine ? `, ranked by an engine written in ${state.engine}` : '') : ''
}

function draw() {
  if (state.out) state.view = 'signin'
  else if (state.view === 'signin' || (state.view === 'account' && !state.account)) state.view = 'feed'
  if (!state.settings.onboarded && !['signin', 'account'].includes(state.view)) state.view = 'topics'
  for (const { id } of sections()) screens[id] = screens.feed
  if (!screens[state.view] || (isFeed() && state.view !== 'feed' && !sectionOf(state.view))) state.view = 'feed'
  drawn = drawing()
  document.body.dataset.screen = isFeed() ? (state.view === 'feed' ? 'feed' : 'section') : state.view === 'tonight' ? 'tonight' : 'page'
  document.body.className = floor()     // the feed gives its top the colour of its first video
  drawSide()
  screens[state.view].draw()
  comeAlive()
  if (state.topics.length && !isFeed()) openUp()          // the feed does this itself, once it has videos
  document.title = state.view === 'feed' ? 'Deepcut' : `${screens[state.view].name ?? $('title').textContent}, Deepcut`
}

function show(view) {
  if (view !== state.view || place.get().path) place.push({ view })
  state.view = view
  say('')
  changeScreen(() => { draw(); scrollTo(0, 0) })
  $('title').focus({ preventScroll: true })
}

function setLength(length) {
  change('settings', [{ length }])
  place.update({ shown: 0 })
  draw()
  if (!$('length').contains(document.activeElement)) $('title').focus({ preventScroll: true })
}

/** Someone who was let in through the early access page comes straight to their feed, so they are welcomed there. */
let hasJustCome = document.documentElement.classList.contains('arriving')
function greet() {
  const { ratings, saved, started, watched } = state.actions
  if (hasJustCome && state.account && state.settings.onboarded && ![ratings, saved, started, watched].some(x => Object.keys(x).length)) store.set('welcome', true)
  hasJustCome = false
}

/** The server answered. The screen is built again only if it is the first time, or setting up was finished in another tab. */
function stateArrived(wasOff) {
  if (wasOff) say('Connected to the server.')
  greet()
  if (drawn !== drawing() || $('view').querySelector('[data-off]')) return draw()
  drawSide()
  screens[state.view].update?.()
}
let drawn
const drawing = () => state.view + state.settings.onboarded

function feedsArrived(isQuiet) {
  if (['taste', 'tonight'].includes(state.view) || (isFeed() && (!isQuiet || !state.deck.length))) screens[state.view].update()
  else if (isFeed()) drawEnd()          // the cards stay, but what follows them can have changed
}

// Start

for (const node of $('nav').children) node.prepend(icon(node.dataset.view))
for (const id of ['nav', 'lanes']) $(id).addEventListener('click', event => {
  const view = event.target.closest('button')?.dataset.view
  if (view) show(view)
})
$('length').addEventListener('change', event => setLength(event.target.value))
$('collect').addEventListener('click', async () => {
  try {
    const { collector } = await api.collect(state.settings.picks)
    state.collector = collector
    drawSide()
    planPoll()
    say(collector.state === 'working' ? 'Deepcut looks for new videos now. This takes a while, and new ones are offered here.' : collector.message)
  } catch (error) { failed(error, true) }
})
$('close-note').addEventListener('click', () => { const run = onNoteClose; say(''); run?.(); $('title').focus({ preventScroll: true }) })
$('done').addEventListener('click', () => {
  if (!state.settings.onboarded) {
    if (state.account) store.set('welcome', true)
    change('settings', [{ onboarded: true, picks: state.settings.picks }])
  }
  show('feed')
})
$('copy').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText($('command').textContent)
    say('Copied.')
  } catch {
    getSelection().selectAllChildren($('command'))
    say('Press Ctrl+C or Command+C to copy the selected command.')
  }
})
for (const event of ['pointermove', 'pointerdown', 'keydown', 'wheel']) $('view').addEventListener(event, () => { state.touched = true }, { passive: true })
// By keyboard, all of what has focus is in sight. Browsers leave it half outside a row that slides sideways, and Safari under the message bar.
document.addEventListener('focusin', ({ target }) => {
  if (target.matches(':is(a, button, input, summary):focus-visible')) target.scrollIntoView({ block: 'nearest', inline: 'nearest' })
})
addEventListener('popstate', () => { state.view = place.get().view ?? 'feed'; say(''); draw() })
addEventListener('pageshow', event => { if (event.persisted) { markCards(); connect() } })     // Back from a video
addEventListener('storage', event => { if (event.key?.startsWith('deepcut.' + OUTBOX)) { applyOutbox(); drawSide(); markCards() } })
addEventListener('focus', connect)
document.addEventListener('visibilitychange', () => { if (!document.hidden) connect() })

function start() {
  if (/Win/.test(navigator.platform)) $('command').textContent = 'start.bat'
  $('demo').hidden = !api.demo
  recallAccount()
  recall()
  state.view = place.get().view ?? 'feed'
  // Without anything remembered, wait a moment for the server instead of showing the first run to everyone.
  if (state.topics.length) draw()
  else { $('title').textContent = 'Deepcut'; $('view').replaceChildren(loading('Starting.')) }
  const { opened: video } = place.get()
  if (video && isStarted(video.id)) askAfter(video)
  connect().then(() => { if (!state.topics.length && !state.out) draw() })
}
start()
