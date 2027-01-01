// One video card, and the slot that takes its place when it is hidden.

const PART_NAMES = {
  match: 'Topic match', found: 'Found in searches', niche: 'Small audience',
  lasting: 'Still useful later', depth: 'Depth', hype: 'Hype (lowers the score)',
}

/** The thumbnail, over a plain tile that shows the minutes. The tile is what stays if the picture fails. */
function tile(video, large) {
  const mins = String(Math.max(1, Math.round(video.secs / 60)))
  const tone = Math.max(0, state.topics.findIndex(t => t.id === video.topic)) % 3
  // hqdefault exists for every video; its black bars fall outside the 16:9 crop.
  const src = `https://i.ytimg.com/vi/${encodeURIComponent(video.id)}/${large ? 'hqdefault' : 'mqdefault'}.jpg`
  const img = h('img', { src, alt: '', loading: large ? 'eager' : 'lazy' })
  img.addEventListener('error', () => img.remove())
  // For a missing video YouTube sends a tiny grey picture instead of an error.
  img.addEventListener('load', () => { if (img.naturalWidth <= 120) img.remove() })
  // The title is the link for keyboards and screen readers; this one is for the pointer.
  return h('a', { class: `tile tone-${tone}`, tabindex: -1, 'aria-hidden': 'true', ...linkTo(video) },
    h('span', { class: mins.length > 2 ? 'mins long' : 'mins' }, mins, h('small', {}, 'min')),
    img, h('span', { class: 'clock' }, clock(video.secs)))
}

/** Opens in this tab, except in the demo: that can sit inside a frame, where YouTube refuses to open. */
function linkTo(video) {
  const href = 'https://www.youtube.com/watch?v=' + encodeURIComponent(video.id)
  return api.demo ? { href, target: '_blank', rel: 'noopener' } : { href }
}

/** The reason as a sentence. Opening it shows the numbers behind the rank. */
function reason(video) {
  const why = sentence(video.why)
  const parts = Object.entries(isObject(video.parts) ? video.parts : {}).filter(([, n]) => typeof n === 'number')
  if (!parts.length) return h('p', { class: 'why' }, why)
  const rows = parts.map(([name, n]) => {
    const fill = h('i')
    fill.style.width = Math.min(1, Math.max(0, n)) * 100 + '%'
    return h('div', {}, h('dt', {}, PART_NAMES[name] ?? name), h('dd', {}, h('span', { class: 'meter', 'aria-hidden': 'true' }, fill), n.toFixed(2)))
  })
  return h('details', { class: 'why' }, h('summary', {}, why || 'How it was ranked'), h('dl', {}, ...rows))
}

/** A button that stays yellow while it is on. */
function toggle(label, title, on, change) {
  const button = h('button', { type: 'button', 'aria-label': `${label}: ${title}`, 'aria-pressed': on, onclick: () => {
    on = !on
    button.setAttribute('aria-pressed', on)
    change(on)
  } }, label)
  return button
}

/** Builds the list item for a video. In the saved list, taking a video out is what empties the slot. */
function card(video, { large = false, inSaved = false } = {}) {
  const item = h('li')
  const topic = state.topics.find(t => t.id === video.topic)?.name ?? video.topicName ?? ''

  const facts = [viewCount(video.views), age(video.published, video.at)].filter(Boolean).join(', ')

  const good = toggle('Good', video.title, state.ratings[video.id]?.good === true, on => rate(video, on ? true : null))
  const hide = h('button', { type: 'button', 'aria-label': 'Not for me: ' + video.title, onclick: () => {
    const before = state.ratings[video.id]?.good ?? null
    rate(video, false)
    empty('Hidden.', () => rate(video, before))
  } }, 'Not for me')
  const save = toggle('Save', video.title, state.saved.some(v => v.id === video.id), on => {
    setSaved({ ...video, topicName: topic }, on)
    if (!on && inSaved) empty('Removed from saved.', () => setSaved(video, true))
  })

  const article = h('article', {},
    tile(video, large),
    h('h2', {}, h('a', { ...linkTo(video), dir: 'auto' }, video.title)),
    h('p', { class: 'topic' }, topic),
    h('p', { class: 'meta' }, h('span', { class: 'sr' }, `Length ${clock(video.secs)}. `),
      // The name stands apart, so one in Arabic or Hebrew can't reorder the numbers after it.
      ...(video.channel ? [h('bdi', {}, video.channel)] : []), facts && video.channel ? ', ' + facts : facts),
    reason(video),
    h('div', { class: 'acts' }, good, ...(inSaved ? [] : [hide]), save))
  item.append(article)

  /** Swaps the card for a slot of the same size, so nothing moves and focus lands on Undo. */
  function empty(message, undo) {
    const slot = h('div', { class: 'slot' },
      h('p', {}, h('b', {}, message), ' ', h('bdi', {}, video.title)),
      h('button', { type: 'button', 'aria-label': `Undo. ${message} ${video.title}`, onclick: () => {
        undo()
        const fresh = card(video, { large, inSaved })
        item.replaceWith(fresh)
        fresh.querySelector('h2 a').focus({ preventScroll: true })
        drawEnd()
      } }, 'Undo'))
    slot.style.minHeight = article.getBoundingClientRect().height + 'px'
    article.replaceWith(slot)
    slot.querySelector('button').focus({ preventScroll: true })
    drawEnd()
  }
  return item
}
