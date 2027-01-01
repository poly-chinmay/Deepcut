// The taste test: a blind comparison of Deepcut's picks with YouTube's own order.

let test = null            // the open test: {id, topic, videos, answers}. Kept when the user looks at another screen.
const SIDE_NAMES = { deepcut: 'Deepcut', youtube: 'YouTube' }

screens.test = {
  async draw() {
    $('title').textContent = 'Taste test'
    if (test) return drawQuestions()
    $('view').replaceChildren(loading('Getting your results.'))
    try {
      const { overall, sessions } = await api.tests()
      if (state.view === 'test') drawIntro(overall, Array.isArray(sessions) ? sessions : [])
    } catch (error) { if (state.view === 'test') $('view').replaceChildren(problem(error, () => this.draw())) }
  },
}

function drawIntro(overall, sessions) {
  const { picks } = state.settings
  const topics = state.topics.filter(t => t.count && !t.section).sort((a, b) => picks.includes(b.id) - picks.includes(a.id))
  const items = topics.map(t => h('li', {}, button(t.name, event => startTest(t, event.currentTarget), { class: 'pick' })))
  const shown = Math.max(6, topics.filter(t => picks.includes(t.id)).length)
  const row = h('ul', { class: 'choices' }, items.slice(0, shown))
  const more = items.length > shown && button('Show all topics', () => { row.append(...items.slice(shown)); more.remove(); items[shown].firstChild.focus() }, { class: 'plain' })
  $('view').replaceChildren(
    h('p', { class: 'intro' }, 'You get up to 10 videos on one topic, without being told which is which. Five are the top of YouTube’s own search, and five are Deepcut’s picks from the same results. Say which ones you would watch, and then see whose picks you liked more. Topics outside your feed are fairest, because you have not seen Deepcut’s picks for them.'),
    topics.length ? part('Pick a topic to start', '', row, more) : emptyState('No topic has videos yet.', comingWords()),
    overallPart(overall),
    sessions.length ? part('Your tests', '', h('ul', { class: 'rows' }, sessions.map(s => h('li', {}, h('p', {}, h('b', {}, s.name ?? topicOf(s.topic)?.name), h('span', {}, sides(s)), h('small', {}, when(s.at))))))) : '')
}

const sides = s => `Deepcut ${s.deepcut.would_watch} of ${s.deepcut.of}, YouTube ${s.youtube.would_watch} of ${s.youtube.of}`

async function startTest(topic, node) {
  node.disabled = true
  try {
    const data = await api.startTest(topic.id)
    test = { ...data, videos: list(data.videos, isVideoLike), answers: {} }
  } catch (error) { node.disabled = false; return failed(error, true) }
  if (state.view !== 'test') return
  drawQuestions()
  scrollTo(0, 0)
  $('title').focus({ preventScroll: true })
}

function drawQuestions() {
  const { videos, answers } = test
  $('title').textContent = `Would you watch these?`
  const finish = button('', finishTest, { class: 'solid' })
  const mark = () => {
    const left = videos.filter(v => !(v.id in answers)).length
    finish.disabled = Boolean(left)
    finish.textContent = left ? `${left} left to answer` : 'See whose picks you liked'
  }
  const question = (video, i) => {
    const pair = [['Would watch', true], ['Wouldn’t', false]].map(([label, value]) => button(label, () => { answers[video.id] = value; markPair(); mark() }, { 'aria-label': `${label}: ${video.title}` }))
    const markPair = () => pair.forEach((node, j) => node.setAttribute('aria-pressed', answers[video.id] === (j === 0)))
    markPair()
    const img = h('img', { src: `https://i.ytimg.com/vi/${encodeURIComponent(video.id)}/mqdefault.jpg`, alt: '', loading: 'lazy', onerror: () => img.remove(), onload: () => { if (img.naturalWidth <= 120) img.remove() } })
    return h('li', {}, h('article', {}, h('div', { class: `tile tone-${i % 3}`, 'aria-hidden': 'true' }, h('span', { class: 'mins' }, i + 1), img),
      h('h2', { dir: 'auto' }, video.title), h('p', { class: 'meta' }, h('bdi', {}, video.channel ?? '')), h('div', { class: 'acts' }, pair)))
  }
  $('view').replaceChildren(h('p', { class: 'intro' }, `${topicOf(test.topic)?.name ?? 'Your topic'}. Go by what you see here, as you would on YouTube.`),
    h('ul', { class: 'grid' }, videos.map(question)), h('div', { class: 'finish' }, finish, button('Stop this test', () => { test = null; draw(); $('title').focus({ preventScroll: true }) }, { class: 'plain' })))
  mark()
}

async function finishTest(event) {
  const node = event.currentTarget
  node.disabled = true
  try {
    const { result, overall } = await api.finishTest(test.id, test.answers)
    test = null
    if (state.view === 'test') drawResult(result, overall)
  } catch (error) { node.disabled = false; failed(error, true) }
}

function drawResult(result, overall) {
  const side = name => h('div', { class: 'side' }, h('h2', {}, SIDE_NAMES[name]),
    h('p', { class: 'huge' }, result[name].would_watch, h('small', {}, ` of ${result[name].of}`)), h('p', {}, 'you would watch'))
  const [a, b] = [result.deepcut, result.youtube].map(s => s.would_watch / s.of)
  $('title').textContent = a > b ? 'This time you liked Deepcut’s picks more' : a < b ? 'This time you liked YouTube’s picks more' : 'This time it is a tie'
  $('view').replaceChildren(h('div', { class: 'sides' }, side('deepcut'), side('youtube')),
    overallPart(overall),
    part('Who picked what', '', h('ul', { class: 'rows' }, list(result.videos, isVideoLike).map(v => h('li', {}, h('p', {},
      h('b', {}, list(v.sources, s => SIDE_NAMES[s]).map(s => SIDE_NAMES[s]).join(' and ')),
      h('a', { ...linkTo({ ...v, topic: result.topic }), dir: 'auto' }, v.title), h('small', {}, v.answer ? 'You would watch it' : 'You wouldn’t watch it')))))),
    button('Do another test', () => { draw(); scrollTo(0, 0); $('title').focus({ preventScroll: true }) }, { class: 'solid' }))
  scrollTo(0, 0)
  $('title').focus({ preventScroll: true })
}

/** The result over all tests. The server decides what may be claimed; this only shows it. */
function overallPart(overall) {
  if (!overall?.sessions) return ''
  const points = x => (x > 0 ? '+' : x < 0 ? '−' : '') + Math.round(Math.abs(x) * 100)
  const rate = name => {
    const fill = h('i')
    fill.style.width = overall[name] * 100 + '%'
    return h('div', {}, h('dt', {}, SIDE_NAMES[name]), h('dd', {}, h('span', { class: 'meter', 'aria-hidden': 'true' }, fill), Math.round(overall[name] * 100) + '%'))
  }
  const [low, high] = overall.interval ?? []
  return part(`Over ${count(overall.sessions, 'test')}`, overall.message,
    h('dl', { class: 'rates' }, rate('deepcut'), rate('youtube')),
    h('p', { class: 'about' }, 'The share of each side’s picks that you would watch.', overall.interval && (points(low) === points(high)
      ? ' All tests came out the same way, so they can’t show how much chance matters.'
      : ` Deepcut’s lead is between ${points(low)} and ${points(high)} percentage points, with 95% confidence. A minus means YouTube leads.`)))
}
