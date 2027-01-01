// The page itself: what it knows, which screen is open, and how it keeps up with the server.

const PAGE = 24            // cards shown at first and added by Show more
const RETRY = 15000        // ms between tries while the server is off
const isList = v => Array.isArray(v) && v.every(x => typeof x === 'string')
const isSavedList = v => Array.isArray(v) && v.every(x => isObject(x) && typeof x.id === 'string' && typeof x.title === 'string')

const state = {
  topics: [], feeds: {}, job: null,
  live: false,             // the server answered the last time we asked
  firstRun: true,
  view: 'feed',
  deck: [], shown: 0,      // the feed as drawn; newer rankings wait for the next draw
}

/** What the user chose. Read again when another tab changes it, as people keep many new tabs open. */
function readStorage() {
  const picks = store.get('picks', isList, null)
  state.firstRun = picks === null
  state.picks = picks ?? state.picks ?? []
  state.saved = store.get('saved', isSavedList, [])
  state.ratings = store.get('ratings', isObject, {})
  state.unsent = store.get('unsent', isObject, {})     // ratings made while the server was off
  state.length = store.get('length', v => typeof v === 'string' && Object.hasOwn(LENGTHS, v), 'any')
}

function setPicks(picks) {
  state.picks = picks
  if (!state.firstRun) store.set('picks', picks)
}

function setSaved(video, on) {
  const others = state.saved.filter(v => v.id !== video.id)
  state.saved = on ? [video, ...others] : others
  store.set('saved', state.saved)
  drawSide()
}

// Messages

let noteTimer
/** Shows a message. Problems stay until closed; the rest leaves by itself. */
function say(text, { stay = false, showNew = false } = {}) {
  clearTimeout(noteTimer)
  $('note').textContent = text
  $('show-new').hidden = !showNew
  drawBar()
  if (text && !stay && !showNew) noteTimer = setTimeout(() => { if (!$('bar').contains(document.activeElement)) say('') }, 8000)
}

function failed(error) {
  if (error.offline) setLive(false)
  say(error.message, { stay: true })
}

/** The strip at the bottom: a message, the progress of a running job, or both. */
function drawBar() {
  const running = state.job?.state === 'running'
  const text = $('note').textContent
  // Only hidden from sight: screen readers need the message area to exist before its text changes.
  $('bar').classList.toggle('sr', !text && !running)
  $('close-note').hidden = running || !text
  $('progress').hidden = !running
  $('refresh').setAttribute('aria-disabled', running)
  if (!running) return
  const { done, total } = state.job
  $('progress').setAttribute('aria-valuemin', 0)
  $('progress').setAttribute('aria-valuemax', total)
  $('progress').setAttribute('aria-valuenow', done)
  $('progress').setAttribute('aria-valuetext', `${done} of ${total} pages`)
  $('progress').dataset.text = `${done} of ${total} pages`
  $('progress-fill').style.width = (total ? done / total * 100 : 0) + '%'
}

// Screens

function drawSide() {
  for (const button of $('nav').children) {
    if (button.dataset.view === state.view) button.setAttribute('aria-current', 'page')
    else button.removeAttribute('aria-current')
  }
  $('nav').hidden = state.firstRun
  $('saved-count').textContent = state.saved.length || ''
  $('length').hidden = state.firstRun || state.view !== 'feed'
  $('length').querySelector(`[value=${state.length}]`).checked = true
  $('refresh-box').hidden = state.firstRun || !state.live || !state.picks.length
  const times = state.picks.map(id => state.feeds[id]?.at).filter(Boolean)
  $('updated').textContent = times.length
    ? 'Last updated ' + new Date(Math.min(...times) * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
}

function draw() {
  if (state.firstRun) state.view = 'topics'
  const picking = state.view === 'topics'
  const hadFocus = $('view').contains(document.activeElement)
  $('go').hidden = !picking
  $('add').hidden = !picking || !state.live
  $('intro').hidden = !state.firstRun
  drawSide()
  if (picking) {
    $('title').textContent = state.firstRun ? 'What do you want to go deep on?' : 'Topics'
    $('intro').textContent = 'Pick a few topics. Deepcut fills this tab with small, lasting videos on them.'
    drawPicker()
  } else if (state.view === 'saved') {
    $('title').textContent = 'Saved'
    $('view').replaceChildren(...(state.saved.length
      ? [h('ul', { class: 'grid' }, ...state.saved.map(v => card(v, { inSaved: true })))]
      : [emptyState('Nothing saved yet.', 'Press Save on a video and it waits for you here.', 'Go to the feed', () => show('feed'))]))
  } else drawFeed()
  if (hadFocus && document.activeElement === document.body) $('title').focus({ preventScroll: true })
}

function drawFeed() {
  const names = state.picks.map(id => state.topics.find(t => t.id === id)?.name).filter(Boolean)
  $('title').textContent = names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : listWords(names) || 'Your feed'
  state.deck = mix(state.feeds, state.picks, state.ratings, state.length)
  state.shown = Math.min(PAGE, state.deck.length)
  if (!state.deck.length) return $('view').replaceChildren(whyEmpty())
  const grid = h('ul', { class: 'grid feed' }, ...state.deck.slice(0, state.shown).map((v, i) => card(v, { large: i === 0 })))
  $('view').replaceChildren(grid, h('div', { id: 'end' }))
  drawEnd()
}

/** What comes after the last card: more videos, or a way on when every card is hidden. */
function drawEnd() {
  const end = $('end')
  if (!end) return
  const cardsLeft = document.querySelector('.grid article')
  if (state.shown < state.deck.length) {
    end.replaceChildren(h('button', { type: 'button', onclick: () => {
      const fresh = state.deck.slice(state.shown, state.shown + PAGE).map(v => card(v))
      state.shown += fresh.length
      document.querySelector('.grid').append(...fresh)
      drawEnd()
      fresh[0].querySelector('h2 a').focus({ preventScroll: true })
    } }, 'Show more'))
  } else end.replaceChildren(...(cardsLeft ? [] : [whyEmpty()]))
}

function emptyState(title, text, action, onclick) {
  return h('div', { class: 'empty' }, h('h2', {}, title), h('p', {}, text),
    ...(action ? [h('button', { type: 'button', class: 'solid', onclick }, action)] : []))
}

function whyEmpty() {
  if (!state.picks.length) return emptyState('No topics picked.', 'Pick at least one to fill your feed.', 'Pick topics', () => show('topics'))
  const videos = state.picks.flatMap(id => state.feeds[id]?.videos ?? [])
  if (mix(state.feeds, state.picks, state.ratings, 'any').length)
    return emptyState(`Nothing ${LENGTHS[state.length].words}.`, 'Your topics have videos of other lengths.', 'Show any length', () => setLength('any'))
  const title = videos.length ? 'You have been through everything here.' : 'No videos for these topics yet.'
  if (state.live) return emptyState(title, 'Get new videos, or pick more topics.', 'Get new videos', () => refresh(state.picks))
  return emptyState(title, api.demo ? 'Pick more topics to see more saved videos.' : 'Start the feed server to get some, or pick more topics.', 'Pick topics', () => show('topics'))
}

function show(view) {
  state.view = view
  draw()
  scrollTo(0, 0)
  $('title').focus({ preventScroll: true })
}

function setLength(length) {
  state.length = length
  store.set('length', length)
  draw()
}

// Server

function setLive(live) {
  const changed = live !== state.live
  state.live = live
  $('offline').hidden = live || api.demo
  if (!live) state.job = null
  drawBar()
  drawSide()
  if (changed && state.view === 'topics') draw()
}

/** Puts newer videos on screen, unless the user is busy with the cards. Then it asks. */
function showFeeds(feeds, message = '') {
  state.feeds = feeds
  api.keep(state.topics, feeds)
  drawSide()
  const grid = document.querySelector('.grid.feed')
  const isSame = grid && mix(feeds, state.picks, state.ratings, state.length).map(v => v.id).join() === state.deck.map(v => v.id).join()
  const isBusy = grid && (grid.matches(':hover') || grid.contains(document.activeElement) || scrollY > 40)
  if (state.view === 'feed' && !isSame && isBusy) return say(message || 'Your feed has changed.', { showNew: true })
  if (state.view === 'topics' || (state.view === 'feed' && !isSame)) draw()
  if (message) say(message)
}

let connecting = false
async function connect() {
  if (connecting || state.live || api.demo) return
  connecting = true
  try {
    await sendRatings()
    const data = await api.load()
    state.topics = data.topics
    // A rating made while this was loading is newer than the server's list.
    state.ratings = { ...data.ratings }
    for (const [id, rating] of Object.entries(state.unsent)) state.ratings[id] = rating
    store.set('ratings', state.ratings)
    const known = state.picks.filter(id => data.topics.some(t => t.id === id))
    if (known.length !== state.picks.length) setPicks(known)
    const wasOff = !$('offline').hidden
    setLive(true)
    showFeeds(data.feeds, wasOff ? 'Connected to the feed server.' : '')
    if (data.job?.state === 'running') follow(data.job)
  } catch (error) {
    setLive(false)
    if (!error.offline) say(error.message, { stay: true })
  } finally { connecting = false }
}

/** Saves the rating here at once. The cards stay put: a changed order shows on the next load. */
async function rate(video, good) {
  const rating = { good, topic: video.topic, title: video.title, channel: video.channel, secs: video.secs }
  if (good === null) delete state.ratings[video.id]
  else state.ratings[video.id] = rating
  store.set('ratings', state.ratings)
  if (api.demo) return
  state.unsent[video.id] = rating
  store.set('unsent', state.unsent)
  if (!state.live) return
  try {
    await sendRatings()
    state.feeds = await api.feeds()
    api.keep(state.topics, state.feeds)
  } catch (error) { failed(error) }
}

/** Sends waiting ratings one at a time, so a quick undo always arrives after the rating it undoes. */
let sending = Promise.resolve()
function sendRatings() {
  sending = sending.catch(() => {}).then(async () => {
    for (const [id, rating] of Object.entries(state.unsent)) {
      try { await api.rate({ id, ...rating }) } catch (error) { if (error.offline) throw error }
      if (state.unsent[id] === rating) delete state.unsent[id]
      store.set('unsent', state.unsent)
    }
  })
  return sending
}

async function refresh(topics, message = 'Getting new videos.') {
  if (state.job?.state === 'running') return
  try {
    const job = await api.refresh(topics)
    say(message, { stay: true })
    follow(job)
  } catch (error) {
    failed(error)
    // Another tab started one: show that one's progress.
    if (error.status === 409) follow(await api.job().catch(() => null))
  }
}

/** Asks for progress once a second until the job ends. */
async function follow(job) {
  try {
    while (job?.state === 'running') {
      state.job = job
      drawBar()
      await new Promise(done => setTimeout(done, 1000))
      job = await api.job()
    }
    state.job = job
    drawBar()
    if (!job) return
    const data = await api.load()
    state.topics = data.topics
    if (job.state === 'failed') {
      showFeeds(data.feeds)
      say(job.message || 'The update stopped. Your feed is unchanged.', { stay: true })
    } else showFeeds(data.feeds, job.message || 'New videos are in.')
  } catch (error) { failed(error) }
}

// Start

$('nav').addEventListener('click', event => {
  const view = event.target.closest('button')?.dataset.view
  if (view) show(view)
})
$('length').addEventListener('change', event => setLength(event.target.value))
$('refresh').addEventListener('click', () => refresh(state.picks))
$('close-note').addEventListener('click', () => { say(''); $('title').focus({ preventScroll: true }) })
$('show-new').addEventListener('click', () => { say(''); show('feed') })
$('done').addEventListener('click', () => {
  state.firstRun = false
  setPicks(state.picks)
  show('feed')
})
$('add').addEventListener('submit', event => {
  event.preventDefault()
  const name = $('name').value.trim()
  if (name.length < 2) { say('Type a topic name of at least 2 letters.'); $('name').focus() }
  else addTopic(name)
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
addEventListener('storage', () => { readStorage(); drawSide() })
addEventListener('pageshow', event => { if (event.persisted) { readStorage(); drawSide() } })   // Back from a video
addEventListener('focus', connect)
document.addEventListener('visibilitychange', () => { if (!document.hidden) connect() })
setInterval(() => { if (!document.hidden) connect() }, RETRY)

async function start() {
  readStorage()
  $('demo').hidden = !api.demo
  const data = api.cached() ?? await api.saved().catch(() => ({ topics: [], feeds: {} }))
  Object.assign(state, data)
  draw()
  connect()
}
start()
