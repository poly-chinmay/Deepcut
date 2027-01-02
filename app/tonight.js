// Tonight's record: one video a night, and the case for it. Both are made here from the ranked feeds, so the demo works the same way.
// What was picked is kept with the case as it was made that night, because a video leaves the feeds once it is opened.

const MORNING = 4                            // a night lasts until this hour, so a late one doesn't change under your hands
const SITTING = [900, 5400]                  // seconds that suit one evening, when no length is chosen
const NIGHTS = 30                            // kept, as in server/library.py

// Choosing

/** The night it is now, as "2027-01-02". */
function nightOf(at = Date.now()) {
  const date = new Date(at)
  date.setHours(date.getHours() - MORNING)
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(n => String(n).padStart(2, '0')).join('-')
}

const PART = /\b(?:part|pt|lecture|lec|episode|ep|session|chapter|week|day|module|unit|lesson|class|video|vol|volume)s?\b\.?\s*#?(\d+|[ivx]+)\b/gi
/** Whether a title says that other videos come before this one. The first of a series is fine. */
function isLaterPart(title) {
  const isFirst = n => /^(0*[01]|i)$/i.test(n)
  const numbers = [...title.matchAll(PART)].map(m => m[1])
  for (const shape of [/^\s*#?(\d{1,3})(?:\s*[-–—:|]|\.\s)/, /#(\d{1,3})\b/, /\b(\d{1,2}\.\d{1,2})\s*[:–—-]/]) numbers.push(title.match(shape)?.[1])
  return numbers.some(n => n && !isFirst(n)) || /\s(II|III|IV|VI{0,3})(?=\s*(?:$|[(:|–—-]))/.test(title)
}

/** The best video for one night, or undefined. nights: the earlier picks, newest first. */
function chooseRecord(feeds, topics, nights, { length = 'any', isFree = () => true } = {}) {
  const used = nights.flatMap(n => n.picks), ids = new Set(used.map(p => p.id))
  const best = new Map()
  for (const topic of topics) (feeds[topic] ?? []).forEach((v, i) => {
    if (!ids.has(v.id) && isFree(v) && !(best.get(v.id)?.score >= v.score)) best.set(v.id, { ...v, topic, place: i + 1 })
  })
  const pool = [...best.values()].sort((a, b) => b.score - a.score || (a.id < b.id ? -1 : 1))
  const lastTopics = [...new Set(used.map(p => p.topic))].slice(0, Math.min(6, new Set(pool.map(v => v.topic)).size - 1)), lastChannels = used.slice(0, 10).map(p => p.channel_id).filter(Boolean)
  const suits = length === 'any' ? v => v.secs >= SITTING[0] && v.secs <= SITTING[1] : v => LENGTHS[length].test(v.secs)
  // Most important first. When nothing passes them all, the last one is let go.
  const rules = [v => !isLaterPart(v.title), suits, v => !lastTopics.includes(v.topic), v => !lastChannels.includes(v.channel_id)]
  for (let n = rules.length; n >= 0; n--) {
    const found = pool.find(v => rules.slice(0, n).every(rule => rule(v)))
    if (found) return found
  }
}

// The case

const OLD = 7                                // years; until then age speaks for a video that lasted, from then on against it

function duration(secs) {
  const mins = Math.max(1, Math.round(secs / 60)), hours = Math.floor(mins / 60)
  return hours ? count(hours, 'hour') + (mins % 60 ? ' ' + count(mins % 60, 'minute') : '') : count(mins, 'minute')
}

/** {reasons, catch}: up to four true sentences for a video from a feed, the personal ones first, and the best one against it. */
function makeCase(v, topic, now = Date.now() / 1000) {
  const has = phrase => v.why?.some(w => w.startsWith(phrase)), parts = v.parts ?? {}, channel = v.channel || 'its channel'
  const years = typeof v.published_at === 'number' ? Math.floor((now - v.published_at) / 86400 / 365 + .01) : 0
  const word = v.why?.map(w => w.match(/^shares "(.+)" with/)?.[1]).find(Boolean)
  const reasons = [
    has('from a channel you follow') && `You follow ${channel}.`,
    has('from a channel you liked') && `You liked other videos from ${channel}.`,
    word && `Its title has “${word}” in it, like other videos you liked.`,
    has('a length you often like') && 'It has a length you often like.',
    topic.count > 1 && v.place <= 10 && (v.place === 1 ? `Of the ${topic.count.toLocaleString('en')} videos Deepcut has for ${topic.name}, it ranks first for you.`
      : `It is number ${v.place} of the ${topic.count.toLocaleString('en')} videos Deepcut has for ${topic.name}.`),
    has('from a channel about this topic') && `${v.channel || 'Its channel'} makes many videos about this, so it is not a one-off.`,
    v.views < 15000 && `It has only ${viewCount(v.views)}, so it is easy to miss.`,
    parts.lasting >= 1 && years >= 1 && years < OLD && `It is ${count(years, 'year')} old, and nothing in its title ties it to the news of that time.`,
    v.secs >= 2700 ? `${duration(v.secs)} leaves room to go deep.` : v.secs >= 1500 && `${duration(v.secs)} is enough for some detail, and short enough for one evening.`,
  ].filter(Boolean).slice(0, 4)
  if (!reasons.length) reasons.push(`It is the best one left for ${topic.name} that you have not had here yet.`)
  const against = [
    parts.hype > 0 && 'Its title sounds a bit like an advert.',
    parts.match < 1 && `Its title does not mention ${topic.name}, so it may be about something close to it.`,
    isLaterPart(v.title) && 'It is part of a series, so you may miss what came before.',
    v.secs > SITTING[1] && `It takes ${duration(v.secs)}. You may need two evenings.`,
    years >= OLD && `It is ${count(years, 'year')} old, so some details may be out of date.`,
    v.views < 1000 && `Only ${viewCount(v.views)} means that few people have tried it.`,
    v.secs >= 3600 && `It takes ${duration(v.secs)}, so start early.`,
  ].find(Boolean)
  return { reasons, catch: against || null }
}

/** What the video says about itself, when that is more than links and credits. */
function ownWords(snippet) {
  const text = (snippet ?? '').trim()
  return text.length >= 60 && !/https?:|www\.|©|#\w/i.test(text) ? text.replace(/\s*\.\.\.$/, '…') : ''
}

// The screen

const tonights = () => state.actions.nights.find(n => n.night === nightOf())
const earlier = () => state.actions.nights.filter(n => n.night < nightOf())
/** Drawn for noon, so no time zone can move it to another day. */
const nightName = night => new Date(night + 'T12:00').toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })

/** Picks a video for tonight and keeps it. before: the pick that it takes the place of. */
function pickTonight(before) {
  const { ratings, channels, saved } = state.actions
  const isFree = v => !(v.id in ratings) && !isWatched(v.id) && !isStarted(v.id) && channels[v.channel_id]?.rule !== 'block' && !saved.some(s => s.id === v.id)
  const video = chooseRecord(state.feeds, state.settings.picks.filter(topicOf), state.actions.nights, { length: state.settings.length, isFree })
  if (!video) return false
  keepTonight([...(before ? [before] : []), { ...video, ...makeCase(video, topicOf(video.topic)) }])
  return true
}

function keepTonight(picks) {
  change('tonight', [nightOf(), picks.map(p => ({ id: p.id, topic: p.topic, reasons: p.reasons, catch: p.catch ?? null }))], { picks })
}

screens.tonight = {
  draw() {
    $('title').textContent = 'Tonight’s record'
    document.body.className = ''
    this.shown = ''
    if (!state.settings.picks.length) return $('view').replaceChildren(emptyState('No topics picked.', 'Pick at least one, and Deepcut chooses a video from them every night.', 'Pick topics', () => show('topics')), crate())
    if (!tonights()) {
      // Another tab can have picked already, so this waits for the server unless that is off.
      const isReady = state.live === false || (state.live && state.feedKey === feedKey())
      if (!isReady) return $('view').replaceChildren(loading('Choosing tonight’s record.'))
      if (!pickTonight()) return $('view').replaceChildren(emptyState('Nothing to pick from tonight.', state.live ? 'You have been through the best of your topics. More topics help.' : 'This browser has no saved feed for your topics yet.', 'Pick topics', () => show('topics')), crate())
      drawSide()
    }
    const { night, picks } = tonights(), video = picks.at(-1)
    this.shown = night + video.id
    document.body.className = `band ink-${inkOf(video.topic)}`
    $('view').replaceChildren(h('ul', { class: 'grid lead tonight' }, record(video, picks)), crate())
  },
  /** A new night, or another tab picked first. Otherwise the page stays as it is. */
  update() {
    const now = tonights()
    if (!now || this.shown !== now.night + now.picks.at(-1).id) return this.draw()
    markCards()
  },
}

function record(video, picks) {
  const item = h('li'), { id, title } = video, topic = topicOf(video.topic)
  item.video = video
  const facts = [duration(video.secs), viewCount(video.views), age(video.published_at)].filter(Boolean).join(', ')
  const quote = ownWords(video.snippet), ends = h('p', { class: 'ends' })
  const save = toggle('Save', title, () => state.actions.saved.some(v => v.id === id), on => { change('save', [id, on], { video }); drawSide() })
  const swap = picks.length < 2 && button('Pick another', () => {
    if (!pickTonight(video)) return say('There is nothing else to pick from tonight.')
    const redraw = () => { screens.tonight.draw(); $('title').focus({ preventScroll: true }) }
    redraw()
    say('Here is another one. That was the only swap for tonight.', { actions: [['Undo', () => { keepTonight([video]); redraw() }]] })
  })
  item.append(h('article', {}, tile(video, { large: true }),
    h('h2', {}, h('a', { ...linkTo(video), dir: 'auto' }, title)),
    h('p', { class: 'meta' }, video.channel && h('bdi', {}, video.channel), facts && video.channel ? ', ' + facts : facts),
    h('div', { class: 'case' },
      h('h3', {}, 'Why this one'),
      h('ul', {}, (video.reasons ?? []).map(text => h('li', { dir: 'auto' }, text))),
      video.catch && h('p', {}, h('b', {}, 'The catch: '), video.catch)),
    h('div', { class: 'acts' }, h('a', { class: 'watch', ...linkTo(video), 'aria-label': 'Play: ' + title }, icon('play'), 'Play'), save, swap),
    ends),
  quote && h('blockquote', { dir: 'auto' }, h('p', {}, quote), h('footer', {}, 'From its description')))
  item.mark = () => {
    save.mark()
    if (swap) swap.hidden = isWatched(id) || isStarted(id)
    ends.textContent = isWatched(id) ? 'You finished this one. The next record comes tomorrow.' : isStarted(id) ? 'You started this one. It also waits under Continue watching.'
      : `Play it now and it ends at ${when(Date.now() / 1000 + video.secs)}.`
  }
  item.mark()
  return item
}

/** The records of earlier nights. */
function crate(all = false) {
  const nights = earlier(), FEW = 6
  const box = h('section', { class: 'shelf crate', 'aria-labelledby': 'crate-title', hidden: !nights.length })
  box.append(h('h2', { id: 'crate-title' }, 'Earlier nights'),
    h('ul', {}, nights.slice(0, all ? undefined : FEW).map(({ night, picks }) => {
      const v = picks.at(-1), rating = state.actions.ratings[v.id]
      const said = rating === true ? 'You liked it' : rating === false ? 'Not for you' : isWatched(v.id) ? 'Watched' : isStarted(v.id) ? 'Started' : ''
      return h('li', {}, tile(v), h('div', {}, h('p', { class: 'meta' }, nightName(night) + (said && ', ' + said.toLowerCase())),
        h('h3', {}, h('a', { ...linkTo(v), dir: 'auto' }, v.title)), h('p', { class: 'meta' }, h('bdi', {}, v.channel))))
    })),
    !all && nights.length > FEW ? button(`Show all ${nights.length}`, () => { const next = crate(true); box.replaceWith(next); next.querySelector('h3 a').focus({ preventScroll: true }) }) : '')
  return box
}
