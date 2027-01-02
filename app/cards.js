// One video card, and the slot that takes its place when it is hidden.

const PART_NAMES = {
  match: 'Topic match', found: 'Found for this topic', niche: 'Small audience',
  lasting: 'Still useful later', depth: 'Depth', hype: 'Hype (lowers the score)',
}
const isWatched = id => state.actions.watched.includes(id)
const isStarted = id => state.actions.started.some(v => v.id === id)
const ruleOf = video => state.actions.channels[video.channel_id]?.rule ?? null

const INKS = 7
/** The colour of a topic. It belongs to the topic, and moves on only when an earlier pick already has it. */
function inkOf(topicId) {
  const own = id => Math.max(0, state.topics.findIndex(t => t.id === id)) % INKS
  const taken = new Map()
  for (const id of state.settings.picks.slice(0, INKS)) {
    let ink = own(id)
    while ([...taken.values()].includes(ink)) ink = (ink + 1) % INKS
    taken.set(id, ink)
  }
  return taken.get(topicId) ?? own(topicId)
}

const LONGEST = 5400       // seconds; from here on the record is as far out as it goes

/** The video as a record in its sleeve: the longer it is, the further the record sticks out. */
function tile(video, { large, link = true } = {}) {
  const from = size => `https://i.ytimg.com/vi/${encodeURIComponent(video.id)}/${size}.jpg`
  // hq720 is sharp at this size, but not every video has it. hqdefault exists for all.
  const sources = large ? [from('hq720'), from('hqdefault')] : [from('mqdefault')]
  const disc = h('span', { class: 'disc' }, h('span', { class: 'groove' }), large && h('span', { class: 'mins' }, String(Math.max(1, Math.round(video.secs / 60))), h('small', {}, 'min')))
  // The title is the link for keyboards and screen readers; this one is for the pointer.
  const node = h(link ? 'a' : 'div', { class: `tile ink-${inkOf(video.topic)}`, 'aria-hidden': 'true', ...(link && { tabindex: -1, ...linkTo(video) }) },
    disc, h('span', { class: 'sleeve' }, art(video.id), picture(sources, large), h('span', { class: 'play' }, icon('play')), h('span', { class: 'clock' }, clock(video.secs))), large && arm())
  node.style.setProperty('--depth', Math.min(1, video.secs / LONGEST).toFixed(3))
  return node
}

/** A thumbnail that tries the next source when one does not load, and then takes itself away. */
function picture(sources, eager) {
  const [src, ...others] = [sources].flat()
  const next = () => { const source = others.shift(); source ? img.src = source : img.remove() }
  const img = h('img', { src, alt: '', loading: eager ? 'eager' : 'lazy', onerror: next,
    // For a missing video YouTube sends a tiny grey picture instead of an error.
    onload: () => { if (img.naturalWidth <= 120) next() } })
  return img
}

/** A drawn sleeve for a video without a picture. The id picks the drawing, so a video always looks the same. */
function art(id) {
  let seed = 2166136261
  for (const letter of id) seed = Math.imul(seed ^ letter.charCodeAt(0), 16777619)
  const next = n => { seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5; return (seed >>> 0) % n }
  const main = 'currentColor', second = 'var(--second)', either = () => next(3) ? main : second
  const shape = (d, fill) => svg('path', { d, fill })
  const circle = (cx, cy, r, fill) => svg('circle', { cx, cy, r, fill })
  const drawings = [
    () => Array.from({ length: 28 }, (_, i) => {                 // quarter circles in a grid
      const [x, y] = [i % 7 * 23, Math.floor(i / 7) * 23], turn = next(5)
      return turn > 3 ? '' : svg('path', { d: 'M0 0H23A23 23 0 0 1 0 23Z', fill: either(), transform: `translate(${x} ${y}) rotate(${turn * 90} 11.5 11.5)` })
    }),
    () => { const pick = next(12); return Array.from({ length: 12 }, (_, i) => { const tall = 14 + next(70); return shape(`M${i * 13 + 4} 90v-${tall}h8v${tall}z`, i === pick ? second : main) }) },     // levels
    () => { const x = 46 + next(68); return [circle(x, 45, 58, main), circle(x + 14, 45, 38, second), circle(x + 24, 45, 18, main)] },          // nested circles
    () => { const lean = 18 + next(40), pick = next(6); return Array.from({ length: 6 }, (_, i) => shape(`M${i * 30 - 24} 90L${i * 30 - 24 + lean} 0h14L${i * 30 - 10} 90z`, i === pick ? second : main)) },   // slanted beams
    () => { const pick = next(40); return Array.from({ length: 40 }, (_, i) => circle(10 + i % 8 * 20, 9 + Math.floor(i / 8) * 18, 1.5 + next(7), i === pick ? second : main)) },      // dots
    () => { const cut = 30 + next(30); return [shape(`M0 ${cut}Q40 ${cut - 34} 80 ${cut}T160 ${cut}V90H0z`, main), shape(`M0 ${cut + 22}Q40 ${cut - 12} 80 ${cut + 22}T160 ${cut + 22}V90H0z`, second), circle(24 + next(112), 16, 9, main)] },   // waves
  ]
  return svg('svg', { class: 'art', viewBox: '0 0 160 90', preserveAspectRatio: 'xMidYMid slice' }, ...drawings[next(drawings.length)]())
}

/** Opens in this tab, except in the demo: that can sit inside a frame, where YouTube refuses to open. */
function linkTo(video, at) {
  const open = event => { if (event.type === 'click' || event.button === 1) opened(video) }
  return { href: 'https://www.youtube.com/watch?v=' + encodeURIComponent(video.id) + (at ? `&t=${Math.floor(at)}s` : ''), onclick: open, onauxclick: open,
    ...(api.demo && { target: '_blank', rel: 'noopener' }) }
}

/** Opening a video puts it under Continue watching. The question waits in the message bar, also after coming back. */
function opened(video) {
  if (isWatched(video.id)) return
  const { id, title, topic } = video
  if (!isStarted(id)) change('started', [id, true], { video })
  place.update({ opened: { id, title, topic } })
  markCards()
  askAfter({ id, title, topic })
}

function askAfter({ id, title, topic }) {
  const answer = run => () => { place.update({ opened: undefined }); run(); markCards() }
  const rate = good => answer(() => { change('watched', [id, true]); change('rate', [id, good, topicOf(topic)?.id ?? null]); say(good ? 'Thanks. Deepcut looks for more like it.' : 'Thanks. Deepcut shows less like it.') })
  say(`How was it? ${title}`, { stay: true, onclose: answer(() => {}), actions: [
    ['Good', rate(true)], ['Not for me', rate(false)], ['Not finished', answer(() => say('It waits for you under Continue watching.'))]] })
}

/** For a video finished from Continue watching. */
function askTaste({ id, title, topic }) {
  const rate = good => () => { change('rate', [id, good, topicOf(topic)?.id ?? null]); say(good ? 'Thanks. Deepcut looks for more like it.' : 'Thanks. Deepcut shows less like it.') }
  say(`Finished: ${title}`, { stay: true, actions: [['Good', rate(true)], ['Not for me', rate(false)]] })
}

/** Brings the cards on screen up to date without moving them. */
function markCards() {
  for (const item of document.querySelectorAll('.grid > li')) item.mark?.()
  if (state.view === 'learn') screens.learn.update()
}

/** The reason as a sentence. Opening it shows the numbers behind the rank. */
function reason(video) {
  const why = sentence(video.why)
  const parts = Object.entries(isObject(video.parts) ? video.parts : {}).filter(([, n]) => typeof n === 'number')
  if (!parts.length) return why && h('p', { class: 'why' }, why)
  const rows = parts.map(([name, n]) => {
    const fill = h('i')
    fill.style.width = Math.min(1, Math.max(0, n)) * 100 + '%'
    return h('div', {}, h('dt', {}, PART_NAMES[name] ?? name), h('dd', {}, h('span', { class: 'meter', 'aria-hidden': 'true' }, fill), n.toFixed(2)))
  })
  if (typeof video.inside?.substance === 'number') rows.push(h('div', {}, h('dt', {}, 'Substance, from its chapters'), h('dd', {}, video.inside.substance.toFixed(2))))
  if (video.taste) rows.push(h('div', {}, h('dt', {}, 'Your taste'), h('dd', {}, (video.taste > 0 ? '+' : '−') + Math.abs(video.taste).toFixed(2))))
  if (video.repeat) rows.push(h('div', {}, h('dt', {}, 'More from this channel above'), h('dd', {}, '−' + video.repeat.toFixed(2))))
  if (video.seen) rows.push(h('div', {}, h('dt', {}, 'Shown on earlier days'), h('dd', {}, '−' + video.seen.toFixed(2))))
  return h('details', { class: 'why' }, h('summary', {}, why || 'How it was ranked'), h('dl', {}, rows))
}

const isMoment = m => isObject(m) && typeof m.title === 'string' && m.at >= 0
/** A link to the minute in the video where a chapter starts. */
const jump = (video, { at, title }) => h('a', { class: 'jump', ...linkTo(video, at) }, h('span', { class: 'sr' }, 'Play from '), h('b', {}, clock(at)), h('span', { class: 'sr' }, ': '), h('bdi', {}, title))

const icons = { Good: 'good', Save: 'save', 'Not for me': 'bad' }
/** An icon and its word. In the grid the word is left out, and shows as a tooltip. */
const named = (label, name) => [icon(name), h('span', { class: 'word' }, label)]

/** A button that stays filled while it is on. */
function toggle(label, title, isOn, set) {
  const node = button(named(label, icons[label]), () => { set(!isOn()); node.mark() }, { 'aria-label': `${label}: ${title}`, title: label })
  node.mark = () => node.setAttribute('aria-pressed', isOn())
  node.mark()
  return node
}

/** A small menu: a button that shows a few more buttons. Escape or a click elsewhere closes it. */
function menu(title, items) {
  const box = h('div', { class: 'menu', hidden: true })
  const open = button(icon('more'), () => {
    if (!box.hidden) return close()
    box.replaceChildren(...items().map(([label, run]) => button(label, () => { close(); run() })))
    box.hidden = false
    open.setAttribute('aria-expanded', true)
    document.addEventListener('pointerdown', outside, true)        // an iPhone sends no click for a tap on plain text
    open.focus({ preventScroll: true })                            // Safari doesn't by itself, and then Escape would do nothing
  }, { class: 'more', 'aria-label': 'More: ' + title, 'aria-expanded': 'false' })
  const outside = event => { if (!wrap.contains(event.target)) close() }
  const close = () => {
    if (box.contains(document.activeElement)) open.focus({ preventScroll: true })
    box.hidden = true
    open.setAttribute('aria-expanded', false)
    document.removeEventListener('pointerdown', outside, true)
  }
  const wrap = h('div', { class: 'menu-wrap', onkeydown: event => { if (event.key === 'Escape') close() },
    onfocusout: event => { if (event.relatedTarget && !wrap.contains(event.relatedTarget)) close() } }, open, box)
  return wrap
}

/** Builds the list item for a video. In the saved list, taking a video out is what empties the slot. */
function card(video, { large = false, inSaved = false } = {}) {
  const item = h('li'), { id, title } = video, topic = topicOf(video.topic)?.id ?? null     // its topic can have been deleted
  item.video = video
  const facts = [viewCount(video.views), age(video.published_at)].filter(Boolean).join(', ')
  const rating = () => state.actions.ratings[id] ?? null

  const good = toggle('Good', title, () => rating() === true, on => {
    change('rate', [id, on || null, topic])
    if (on) { burst(good); spin(article) }
  })
  const save = toggle('Save', title, () => state.actions.saved.some(v => v.id === id), on => {
    change('save', [id, on], { video })
    drawSide()
    if (on) flyToSaved(article)
    if (!on && inSaved) item.empty('Removed from saved.', () => { change('save', [id, true], { video }); drawSide() })
  })
  const hide = button(named('Not for me', 'bad'), () => {
    const before = rating()
    change('rate', [id, false, topic])
    item.empty('Hidden.', () => change('rate', [id, before, topic]))
  }, { 'aria-label': 'Not for me: ' + title, title: 'Not for me' })
  const more = menu(title, () => {
    const rule = ruleOf(video), channel = video.channel || 'this channel'
    return [
      [isWatched(id) ? 'Mark as not watched' : 'Mark as watched', () => { change('watched', [id, !isWatched(id)]); markCards() }],
      ...(video.channel_id ? [
        [(rule === 'follow' ? 'Unfollow ' : 'Follow ') + channel, () => setRule(video, rule === 'follow' ? null : 'follow')],
        [(rule === 'block' ? 'Stop hiding ' : 'Hide ') + channel, () => setRule(video, rule === 'block' ? null : 'block', inSaved)],
      ] : []),
    ]
  })

  const seen = h('p', { class: 'seen' })
  const article = h('article', { class: `ink-${inkOf(topic)}` },
    tile(video, { large }),
    h('h2', {}, h('a', { ...linkTo(video), dir: 'auto' }, title)),
    h('p', { class: `topic ink-${inkOf(topic)}` }, topicOf(topic)?.name),
    h('p', { class: 'meta' }, h('span', { class: 'sr' }, `Length ${clock(video.secs)}. `),
      // The name stands apart, so one in Arabic or Hebrew can't reorder the numbers after it.
      video.channel && h('bdi', {}, video.channel), facts && video.channel ? ', ' + facts : facts),
    isMoment(video.inside?.moment) && jump(video, video.inside.moment),
    reason(video),
    h('div', { class: 'acts' }, large && h('a', { class: 'watch', ...linkTo(video), 'aria-label': 'Play: ' + title }, icon('play'), 'Play'), good, !inSaved && hide, save, more), seen)
  item.append(article)
  item.mark = () => {
    good.mark(); save.mark()
    seen.textContent = isWatched(id) ? 'Watched' : 'Started'
    seen.hidden = !isWatched(id) && !isStarted(id)
    article.classList.toggle('watched', isWatched(id))
  }
  item.mark()

  /** Swaps the card for a slot of the same size, so nothing moves and focus lands on Undo. */
  item.empty = (message, undo, hasFocus = true) => {
    dropOut(article.querySelector('.tile'))
    const slot = h('div', { class: 'slot' }, h('p', {}, h('b', {}, message), ' ', h('bdi', {}, title)),
      button('Undo', () => { undo(); item.restore(); item.querySelector('h2 a').focus({ preventScroll: true }) }, { 'aria-label': `Undo. ${message} ${title}` }))
    slot.style.minHeight = article.getBoundingClientRect().height + 'px'
    item.replaceChildren(slot)
    if (hasFocus) slot.querySelector('button').focus({ preventScroll: true })
    drawEnd()
  }
  item.restore = () => { item.replaceChildren(article); item.mark(); drawEnd() }
  return item
}

/** Follows or hides a channel. Hiding takes its other cards off the screen too, except saved ones. */
function setRule(video, rule, inSaved) {
  const before = ruleOf(video), set = to => change('channel', [video.channel_id, to], { name: video.channel })
  const name = video.channel || 'the channel'
  set(rule)
  if (rule !== 'block') return say({ follow: `Following ${name}. Its videos move up in your feed.` }[rule] ?? (before === 'block' ? `${name} can show up again.` : `Unfollowed ${name}.`))
  if (inSaved) return say(`${name} stays out of your feed. What you saved stays here.`)
  const items = [...document.querySelectorAll('.grid > li')].filter(item => item.video?.channel_id === video.channel_id && item.querySelector('article'))
  const undo = () => { set(before); for (const item of items) item.restore() }
  for (const item of items) item.empty(`Hidden: everything from ${name}.`, undo, item.video.id === video.id)
}
