// Your taste: what Deepcut has learned, the ranking sliders, and everything the user has rated, followed or hidden.

const percent = { min: 0, max: .6, step: .05, toSlider: Math.abs, toValue: Number }
const SLIDERS = [
  ['niche', 'Small audience', 'Videos that few people have seen', percent],
  ['depth', 'Depth', 'Longer videos, up to 45 minutes', percent],
  ['lasting', 'Lasting', 'Older videos that are not news', percent],
  ['hype', 'Hype penalty', 'Shouting titles and big promises move down', { ...percent, toValue: x => -x }],
  ['niche_views', 'Best audience size', 'The number of views that counts as just right', { min: 2.7, max: 5, step: .1,
    toSlider: Math.log10, toValue: x => Number((10 ** x).toPrecision(2)), words: v => `About ${Number(v).toLocaleString('en')} views` }],
  ['min_secs', 'Shortest video', 'Anything shorter is left out', { min: 3, max: 60, step: 1, toSlider: v => v / 60, toValue: x => x * 60, words: v => count(Math.round(v / 60), 'minute') }],
]
/** How strong a wish is compared with how Deepcut starts out. */
function strength(value, usual) {
  const [a, b] = [Math.abs(value), Math.abs(usual)]
  return a < .01 ? 'Off' : Math.abs(a - b) < .01 ? 'Usual' : a < b * .6 ? 'Much weaker' : a < b ? 'Weaker' : a > b * 1.6 ? 'Much stronger' : 'Stronger'
}
const LENGTH_NAMES = { short: 'Under 20 minutes', medium: '20 to 45 minutes', long: '45 minutes or longer' }

screens.taste = {
  async draw() {
    $('title').textContent = 'Your taste'
    $('view').replaceChildren(loading('Looking at your ratings.'))
    let data
    try { data = await api.taste() } catch (error) {
      if (state.view === 'taste') $('view').replaceChildren(problem(error, () => this.draw()))
      return
    }
    if (state.view !== 'taste') return
    const link = h('a', { download: 'deepcut-export.json' }, 'Download everything Deepcut knows about you')
    api.exportLink().then(href => { link.href = href })
    $('view').replaceChildren(learnedPart(data.taste ?? {}), tuningPart(data.defaults ?? {}), ratingsPart(list(data.ratings, isVideoLike)), channelsPart(), h('p', { class: 'export' }, link), h('p', { class: 'to-test' }, button('Take the taste test', () => show('test'), { class: 'solid' })))
    drawPreview(true)
  },
  update() { if ($('preview')) drawPreview() },
}
const isVideoLike = v => isObject(v) && typeof v.id === 'string' && typeof v.title === 'string'

const part = (title, text, ...content) => h('section', { class: 'part' }, h('h2', {}, title), text && h('p', { class: 'about' }, text), ...content)

// What it has learned

function learnedPart(taste) {
  const columns = [['channels', 'Channels'], ['words', 'Words in titles'], ['lengths', 'Lengths']].map(([kind, title]) => [title, list(taste[kind], t => typeof t?.effect === 'number').slice(0, 6), kind])
  if (!columns.some(([, rows]) => rows.length)) return part('What Deepcut has learned', 'Nothing yet. Rate, save or watch a few videos, and what they have in common shows up here.')
  return part('What Deepcut has learned', 'A bar to the right moves videos up in your feed, a bar to the left moves them down. Ratings count most, and recent ones more than old ones. What you open, save, finish or keep passing by counts a little.',
    h('div', { class: 'learned' }, columns.map(([title, rows, kind]) => h('div', {}, h('h3', {}, title),
      rows.length ? h('ul', {}, rows.map(row => learnedRow(row, kind))) : h('p', { class: 'about' }, 'Nothing clear yet.')))))
}

function learnedRow({ name, effect, good, bad, habits }, kind) {
  const bar = h('i', { class: effect < 0 ? 'down' : 'up' })
  bar.style.width = Math.min(1, Math.abs(effect)) * 50 + '%'
  const votes = [good && `${good} good`, bad && `${bad} not for you`, habits && `${count(habits, 'video')} you didn’t rate`].filter(Boolean).join(', ')
  return h('li', {}, h('bdi', {}, kind === 'lengths' ? LENGTH_NAMES[name] ?? name : name), h('span', { class: 'bar', 'aria-hidden': 'true' }, bar),
    h('small', {}, h('span', { class: 'sr' }, effect < 0 ? 'Moves down: ' : 'Moves up: '), votes))
}

// The sliders

function tuningPart(defaults) {
  const value = key => state.settings.tuning[key] ?? defaults[key] ?? 0
  let timer
  const set = tuning => {
    Object.assign(state.settings, { tuning })                       // at once for the labels, and saved when the hand rests
    clearTimeout(timer)
    timer = setTimeout(() => change('settings', [{ tuning }]), 150)
    reset.disabled = !Object.keys(tuning).length
  }
  const rows = SLIDERS.map(([key, name, hint, { min, max, step, toSlider, toValue, words }]) => {
    const output = h('output', { for: 'tune-' + key })
    const input = h('input', { type: 'range', id: 'tune-' + key, min, max, step, 'aria-describedby': 'hint-' + key, oninput: () => {
      set({ ...state.settings.tuning, [key]: toValue(Number(input.value)) })
      label()
    } })
    const label = () => {
      output.textContent = words ? words(value(key)) : strength(value(key), defaults[key] ?? 0)
      input.setAttribute('aria-valuetext', output.textContent)
    }
    const row = h('div', { class: 'slider' }, h('label', { for: 'tune-' + key }, name), output, input, h('p', { id: 'hint-' + key }, hint))
    row.reset = () => { input.value = toSlider(value(key)); label() }
    row.reset()
    return row
  })
  const reset = button('Back to the usual', () => { set({}); for (const row of rows) row.reset(); rows[0].querySelector('input').focus() })
  reset.disabled = !Object.keys(state.settings.tuning).length
  return part('Tune your ranking', 'Every slider changes your feed at once. The list shows what comes first now.',
    h('div', { class: 'tuning' }, h('div', { class: 'sliders' }, rows, reset), h('div', { id: 'preview' })))
}

let previewBefore = []
/** The top of the feed, and how far each video has moved since this screen opened. */
function drawPreview(isFirst) {
  const deck = mix(state.feeds, state.settings.picks, v => state.actions.ratings[v.id] !== false && !isWatched(v.id) && !isStarted(v.id) && LENGTHS[state.settings.length].test(v.secs))
  if (isFirst) previewBefore = deck.map(v => v.id)
  if (!deck.length) return $('preview').replaceChildren(h('p', { class: 'about' }, state.settings.picks.length ? 'Nothing fits these settings.' : 'Pick topics to see your feed change here.'))
  $('preview').replaceChildren(h('h3', {}, 'First in your feed'), h('ol', {}, deck.slice(0, 7).map((v, i) => {
    const was = previewBefore.indexOf(v.id), moved = was - i
    const words = was < 0 ? 'new' : moved > 0 ? `up ${moved}` : moved < 0 ? `down ${-moved}` : ''
    return h('li', {}, h('b', {}, Math.round(v.secs / 60), h('small', {}, ' min')), h('span', { dir: 'auto' }, v.title), h('em', { class: moved > 0 || was < 0 ? 'rise' : '' }, words))
  })))
}

// Ratings and channels

/** A row whose button takes something back, and then offers Undo in the same place. */
function undoRow(main, label, name, take, giveBack) {
  let isOn = true
  const node = button('', () => { isOn = !isOn; (isOn ? giveBack : take)(); mark() })
  const mark = () => { node.textContent = isOn ? label : 'Undo'; node.setAttribute('aria-label', `${node.textContent}: ${name}`); row.classList.toggle('gone', !isOn) }
  const row = h('li', {}, main, node)
  mark()
  return row
}

function ratingsPart(ratings) {
  if (!ratings.length) return part('Your ratings', 'You have not rated anything yet.')
  const row = r => undoRow(h('p', {}, h('b', {}, r.good ? 'Good' : 'Not for me'), h('span', { dir: 'auto' }, r.title), h('small', {}, r.channel)), 'Remove', r.title,
    () => change('rate', [r.id, null, r.topic]), () => change('rate', [r.id, r.good, r.topic]))
  const rows = h('ul', { class: 'rows' }, ratings.slice(0, 8).map(row))
  const more = ratings.length > 8 && button(`Show all ${ratings.length}`, () => {
    const rest = ratings.slice(8).map(row)
    rows.append(...rest)
    more.remove()
    rest[0].querySelector('button').focus({ preventScroll: true })
  })
  return part('Your ratings', 'Remove one and Deepcut forgets it.', rows, more)
}

function channelsPart() {
  const channels = Object.entries(state.actions.channels).sort((a, b) => String(a[1].name).localeCompare(String(b[1].name)))
  const rows = (rule, label) => channels.filter(([, c]) => c.rule === rule).map(([id, { name }]) =>
    undoRow(h('p', {}, h('bdi', {}, name || id)), label, name || id, () => change('channel', [id, null]), () => change('channel', [id, rule], { name })))
  const column = (title, items, none) => h('div', {}, h('h3', {}, title), items.length ? h('ul', { class: 'rows' }, items) : h('p', { class: 'about' }, none))
  return part('Channels', '', h('div', { class: 'learned two' },
    column('Followed', rows('follow', 'Unfollow'), 'None. Use the three dots on a video to follow its channel.'),
    column('Hidden', rows('block', 'Show again'), 'None. Use the three dots on a video to hide its channel.')))
}
