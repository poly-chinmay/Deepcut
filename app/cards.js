// One video card, and the slot that takes its place when it is hidden.

const PART_NAMES = {
  match: 'Topic match', found: 'Found for this topic', niche: 'Small audience',
  lasting: 'Still useful later', depth: 'Depth', hype: 'Hype (lowers the score)',
}
const isWatched = id => state.actions.watched.includes(id)
const isStarted = id => state.actions.started.some(v => v.id === id)
const ruleOf = video => state.actions.channels[video.channel_id]?.rule ?? null

/** The thumbnail, over a plain tile that shows the minutes. The tile is what stays if the picture fails. */
function tile(video, { large, link = true } = {}) {
  const mins = String(Math.max(1, Math.round(video.secs / 60)))
  const picked = state.settings.picks.indexOf(video.topic)        // so topics next to each other look different
  const tone = Math.max(0, picked < 0 ? state.topics.findIndex(t => t.id === video.topic) : picked) % 3
  // hqdefault exists for every video; its black bars fall outside the 16:9 crop.
  const src = `https://i.ytimg.com/vi/${encodeURIComponent(video.id)}/${large ? 'hqdefault' : 'mqdefault'}.jpg`
  const img = h('img', { src, alt: '', loading: large ? 'eager' : 'lazy', onerror: () => img.remove(),
    // For a missing video YouTube sends a tiny grey picture instead of an error.
    onload: () => { if (img.naturalWidth <= 120) img.remove() } })
  // The title is the link for keyboards and screen readers; this one is for the pointer.
  return h(link ? 'a' : 'div', { class: `tile tone-${tone}`, 'aria-hidden': 'true', ...(link && { tabindex: -1, ...linkTo(video) }) },
    h('span', { class: mins.length > 2 ? 'mins long' : 'mins' }, mins, h('small', {}, 'min')),
    img, h('span', { class: 'clock' }, clock(video.secs)))
}

/** Opens in this tab, except in the demo: that can sit inside a frame, where YouTube refuses to open. */
function linkTo(video) {
  const open = event => { if (event.type === 'click' || event.button === 1) opened(video) }
  return { href: 'https://www.youtube.com/watch?v=' + encodeURIComponent(video.id), onclick: open, onauxclick: open,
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
  if (video.taste) rows.push(h('div', {}, h('dt', {}, 'Your taste'), h('dd', {}, (video.taste > 0 ? '+' : '−') + Math.abs(video.taste).toFixed(2))))
  if (video.seen) rows.push(h('div', {}, h('dt', {}, 'Shown on earlier days'), h('dd', {}, '−' + video.seen.toFixed(2))))
  return h('details', { class: 'why' }, h('summary', {}, why || 'How it was ranked'), h('dl', {}, rows))
}

/** A button that stays yellow while it is on. */
function toggle(label, title, isOn, set) {
  const node = button(label, () => { set(!isOn()); node.mark() }, { 'aria-label': `${label}: ${title}` })
  node.mark = () => node.setAttribute('aria-pressed', isOn())
  node.mark()
  return node
}

/** A small menu: a button that shows a few more buttons. Escape or a click elsewhere closes it. */
function menu(title, items) {
  const box = h('div', { class: 'menu', hidden: true })
  const open = button('', () => {
    if (!box.hidden) return close()
    box.replaceChildren(...items().map(([label, run]) => button(label, () => { close(); run() })))
    box.hidden = false
    open.setAttribute('aria-expanded', true)
    document.addEventListener('click', outside, true)
  }, { class: 'more', 'aria-label': 'More: ' + title, 'aria-expanded': 'false' })
  const outside = event => { if (!wrap.contains(event.target)) close() }
  const close = () => {
    if (box.contains(document.activeElement)) open.focus({ preventScroll: true })
    box.hidden = true
    open.setAttribute('aria-expanded', false)
    document.removeEventListener('click', outside, true)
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

  const good = toggle('Good', title, () => rating() === true, on => change('rate', [id, on || null, topic]))
  const save = toggle('Save', title, () => state.actions.saved.some(v => v.id === id), on => {
    change('save', [id, on], { video })
    drawSide()
    if (!on && inSaved) item.empty('Removed from saved.', () => { change('save', [id, true], { video }); drawSide() })
  })
  const hide = button('Not for me', () => {
    const before = rating()
    change('rate', [id, false, topic])
    item.empty('Hidden.', () => change('rate', [id, before, topic]))
  }, { 'aria-label': 'Not for me: ' + title })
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
  const article = h('article', {},
    tile(video, { large }),
    h('h2', {}, h('a', { ...linkTo(video), dir: 'auto' }, title)),
    h('p', { class: 'topic' }, topicOf(topic)?.name),
    h('p', { class: 'meta' }, h('span', { class: 'sr' }, `Length ${clock(video.secs)}. `),
      // The name stands apart, so one in Arabic or Hebrew can't reorder the numbers after it.
      video.channel && h('bdi', {}, video.channel), facts && video.channel ? ', ' + facts : facts),
    reason(video),
    h('div', { class: 'acts' }, good, !inSaved && hide, save, more), seen)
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
