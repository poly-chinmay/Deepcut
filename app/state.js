// What the page knows, and how it stays in step with the server.
// Every change is applied here at once, kept in an outbox, and sent in order as soon as the server answers.

const isVideo = v => isObject(v) && typeof v.id === 'string' && typeof v.title === 'string' && v.secs > 0
const isTopic = t => isObject(t) && typeof t.id === 'string' && typeof t.name === 'string'
const list = (value, isGood) => Array.isArray(value) ? value.filter(isGood) : []
const isChange = c => isObject(c) && Array.isArray(c.args) && Object.hasOwn(APPLY, c.method)

const api = window.DEEPCUT_LIBRARY ? demoApi : httpApi

const state = {
  live: null,              // null until the first answer, then whether the server answered the last time
  topics: [], feeds: {}, feedKey: '',
  settings: { picks: [], length: 'any', tuning: {}, onboarded: false },
  actions: { ratings: {}, saved: [], started: [], watched: [], channels: {}, nights: [], paths: {} },
  collector: null, counts: null, engine: '',
  view: 'feed',
  deck: [], shown: 0,      // the feed as drawn; newer rankings wait for the next draw
  touched: false,          // the user has done something with the cards since they were drawn
}

/** Keeps only what the page can draw, whatever the source. */
function take(data) {
  const { settings = {}, actions = {} } = data
  state.topics = list(data.topics, isTopic)
  state.settings = {
    picks: list(settings.picks, id => state.topics.some(t => t.id === id)),
    length: Object.hasOwn(LENGTHS, settings.length) ? settings.length : 'any',
    tuning: isObject(settings.tuning) ? settings.tuning : {},
    onboarded: settings.onboarded === true,
  }
  state.actions = {
    ratings: isObject(actions.ratings) ? { ...actions.ratings } : {},
    saved: list(actions.saved, isVideo),
    started: list(actions.started, isVideo),
    watched: list(actions.watched, id => typeof id === 'string'),
    channels: isObject(actions.channels) ? { ...actions.channels } : {},
    nights: list(actions.nights, n => isObject(n) && typeof n.night === 'string' && Array.isArray(n.picks) && n.picks.length > 0 && n.picks.every(isVideo)),
    paths: takePaths(actions.paths),
  }
  state.counts = isObject(data.counts) ? data.counts : null
}
const takePaths = paths => Object.fromEntries(Object.entries(isObject(paths) ? paths : {}).filter(([, p]) => isObject(p)).map(([id, p]) => [id, { at: p.at, out: list(p.out, x => typeof x === 'string'),
  steps: list(p.steps, s => isObject(s) && typeof s.name === 'string').map(s => ({ name: s.name, videos: list(s.videos, isVideo) })).filter(s => s.videos.length) }]).filter(([, p]) => p.steps.length))
const takeFeeds = feeds => Object.fromEntries(Object.entries(isObject(feeds) ? feeds : {}).map(([id, videos]) => [id, list(videos, isVideo)]))

function remember() {
  if (api.demo) return
  const { topics, feeds, feedKey, settings, actions, counts } = state
  store.set('seen', { topics, feeds, feedKey, settings, actions, counts })
}

/** The last thing this browser saw, so the first paint is instant and works without the server. */
function recall() {
  const seen = api.demo ? null : store.get('seen', isObject, null)
  if (!seen) return
  take(seen)
  state.feeds = takeFeeds(seen.feeds)
  state.feedKey = String(seen.feedKey)
  applyOutbox()
}

// Changes

const without = (items, id) => items.filter(item => (item.id ?? item) !== id)
const APPLY = {
  rate([id, good]) { if (good === false) APPLY.started([id, false]); if (good === null) delete state.actions.ratings[id]; else state.actions.ratings[id] = good },
  save([id, on], { video } = {}) { state.actions.saved = [...(on && isVideo(video) ? [video] : []), ...without(state.actions.saved, id)] },
  started([id, on], { video } = {}) { state.actions.started = [...(on && isVideo(video) ? [video] : []), ...without(state.actions.started, id)] },
  watched([id, on]) { if (on) APPLY.started([id, false]); state.actions.watched = [...without(state.actions.watched, id), ...(on ? [id] : [])] },
  channel([id, rule], { name } = {}) { if (rule) state.actions.channels[id] = { rule, name }; else delete state.actions.channels[id] },
  path([topic, path], { full } = {}) { if (path && full) state.actions.paths[topic] = full; else if (!path) delete state.actions.paths[topic] },   // full has the videos, path only their ids
  settings([changes]) { Object.assign(state.settings, changes) },
  tonight([night], { picks } = {}) { if (picks) state.actions.nights = [{ night, picks }, ...state.actions.nights.filter(n => n.night !== night)].slice(0, NIGHTS) },
  shown() {},              // only the server needs to know
}

/** Waiting changes, oldest first. Each has its own place in storage, because two tabs writing one shared list would lose some. */
const outbox = () => store.keys(OUTBOX).map(key => ({ ...store.get(key, isChange, null), key })).filter(isChange)
const OUTBOX = 'outbox.', tab = Math.random().toString(36).slice(2, 8)
const applyOutbox = (waiting = outbox()) => { for (const c of waiting) APPLY[c.method](c.args, c.info) }

let changes = 0, kept = 0
const keep = (method, args, info) => store.set(`${OUTBOX}${Date.now()}-${String(++kept).padStart(6, '0')}-${tab}`, { method, args, info })
/** info is what only this page needs, like the saved video itself. */
function change(method, args, info) {
  changes++
  APPLY[method](args, info)
  const isSame = c => c.method === method && (method === 'settings' || c.args[0] === args[0])
  const same = outbox().filter(isSame), earlier = same.at(-1)
  if (method === 'settings' && earlier) args = [{ ...earlier.args[0], ...args[0] }]
  keep(method, args, info)
  for (const c of same) store.remove(c.key)
  if (method !== 'settings' && method !== 'path') state.feedKey = ''     // the same topics now rank differently
  remember()
  if (state.live !== false) return sync(method !== 'settings')
}

/** Sends waiting changes one at a time, also when several tabs are open. A refused one is dropped, and explained. One that came too soon waits. */
let sending = Promise.resolve(), busyUntil = 0
function send() {
  const work = async () => {
    for (let next; (next = outbox()[0]);) {
      const wait = (busyUntil - Date.now()) / 1000
      if (wait > 0) throw Object.assign(new Error('Deepcut is busy.'), { wait })
      try { await api[next.method](...next.args) } catch (error) {
        if (error.offline || error.wait || error.status === 401) throw error        // kept until there is a server with time for it, or someone signed in
        if (!next.info?.old) say(error.message, { stay: true })
      }
      store.remove(next.key)
    }
  }
  const alone = () => api.demo || !navigator.locks ? work() : navigator.locks.request('deepcut-outbox', work)
  return sending = sending.catch(() => {}).then(alone)
}

// Loading

/** Changes when the feed on the server must have changed: new videos, other picks, tuning or channels, a new day here. */
const feedKey = () => JSON.stringify([wanted().map(id => { const t = topicOf(id); return [id, t?.at, t?.count] }),
  state.settings.tuning, state.actions.channels, new Date().toDateString()])
/** The topics whose feeds are loaded: the picked ones, and the sections, which always have their screen. */
const wanted = () => [...new Set([...state.settings.picks, ...sections().map(t => t.id)])]
/** Sections, like Comedy, have a screen of their own, whether or not someone also picked them for the feed. */
const sections = () => state.topics.filter(t => t.section)
const sectionOf = view => sections().find(t => t.id === view)
/** The topics whose videos this screen shows. */
const lane = () => sectionOf(state.view) ? [state.view] : state.settings.picks
const topicOf = id => state.topics.find(t => t.id === id)
const names = ids => ids.map(id => topicOf(id)?.name).filter(Boolean)

async function loadFeeds(isQuiet) {
  const key = feedKey(), picks = wanted()
  if (key === state.feedKey) return
  const before = changes
  const feeds = picks.length ? takeFeeds((await api.feed(picks)).feeds) : {}
  if (before !== changes) return                          // a newer change brings its own feed
  Object.assign(state, { feeds, feedKey: key })
  remember()
  feedsArrived(isQuiet)
}

async function sync(isQuiet) {
  try {
    await send()
    await loadFeeds(isQuiet)
  } catch (error) { failed(error) }
}

/** Loads everything from the server. Runs at the start, when the user comes back to this tab, and on a timer. */
let connecting = null
function connect() {
  return connecting ??= (async () => {
    try {
      await send()
      const before = changes, onTheWay = outbox()     // these can arrive after the answer was made
      const data = await api.state()
      if (!meet(data.account)) return
      // A change made while this was loading is newer than the answer.
      if (before === changes) take(data)
      else Object.assign(state, { topics: list(data.topics, isTopic), counts: data.counts })
      Object.assign(state, { collector: isObject(data.collector) ? data.collector : null, engine: data.engine })
      moveOldData()
      applyOutbox([...onTheWay, ...outbox()])
      const wasOff = state.live === false
      state.live = true
      remember()
      stateArrived(wasOff)
      await loadFeeds(false)
    } catch (error) { failed(error) } finally {
      connecting = null
      planPoll()
    }
  })()
}

let poll
function planPoll() {
  clearTimeout(poll)
  if (api.demo || state.out) return
  const now = state.collector?.state
  const isBusy = now === 'working' || (now === 'idle' && !state.collector.by_itself && state.settings.picks.some(id => !topicOf(id)?.count))
  poll = setTimeout(() => { if (!document.hidden) connect() }, Date.now() < busyUntil ? busyUntil - Date.now() : !state.live ? 10000 : isBusy ? 5000 : 60000)
}

/** The server asked for a break. What is on the page stays, changes stay in the outbox, and everything goes on by itself after it. */
function rest(wait) {
  busyUntil = Math.max(busyUntil, Date.now() + wait * 1000)
  planPoll()
}

/** Version 1 kept picks, saved videos and ratings in the browser only. They move to the server once. */
function moveOldData() {
  const picks = store.get('picks', isIds, null)
  if (!picks) return
  const ratings = store.get('ratings', isObject, {})
  const saved = list(store.get('saved', Array.isArray, []), isVideo)
  for (const key of ['picks', 'saved', 'ratings', 'unsent', 'length', 'cache']) store.remove(key)
  if (state.settings.onboarded) return
  for (const [id, r] of Object.entries(ratings)) if (typeof r?.good === 'boolean') change('rate', [id, r.good, r.topic], { old: true })
  for (const video of saved.reverse()) change('save', [video.id, true], { video, old: true })
  change('settings', [{ picks: picks.filter(topicOf), onboarded: true }], { old: true })
}
