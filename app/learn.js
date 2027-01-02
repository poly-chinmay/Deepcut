// Learn: a path through each topic, from the basics to advanced, and how far you are on it.
// A path is only a suggestion until you start it. From then on it stays as it is, also when the library grows.

const plainPath = path => ({ steps: path.steps.map(s => ({ name: s.name, videos: s.videos.map(v => v.id) })), out: path.out })
const keepPath = (topic, path) => change('path', [topic, path && plainPath(path)], { full: path })
const onPath = path => path.steps.flatMap(s => s.videos)
const doneOn = path => onPath(path).filter(v => isWatched(v.id)).length

/** Rounded as a person would say it. */
function longTime(secs) {
  const hours = secs / 3600
  return hours < 1 ? count(Math.max(1, Math.round(secs / 60)), 'minute') : hours < 10 ? `${count(Math.round(hours * 2) / 2, 'hour')}` : count(Math.round(hours), 'hour')
}

const learn = { topic: null, draft: null, drawn: '', videos: new Map() }     // draft: the open path before it is started; videos: what each topic's path can use

async function pathVideos(topic) {
  const key = JSON.stringify([topicOf(topic)?.at, topicOf(topic)?.count, state.actions.channels])      // other answers only when these change
  const known = learn.videos.get(topic)
  if (known?.key === key) return known.videos
  const videos = list((await api.pathVideos(topic)).videos, isVideo)
  learn.videos.set(topic, { key, videos })
  return videos
}
/** Videos that can come onto a path now: not watched already, and not marked "Not for me". */
const freshOnes = videos => videos.filter(v => !isWatched(v.id) && state.actions.ratings[v.id] !== false)

screens.learn = {
  draw() {
    const topic = topicOf(place.get().path)
    Object.assign(learn, { topic: topic?.id ?? null, draft: null })
    topic ? drawPath() : drawPaths()
  },
  /** Watching, rating and the server's answers all end up here. Drawn again only if something on this screen changed. */
  update() {
    if (learn.topic && !topicOf(learn.topic)) return draw()
    if (learnKey() === learn.drawn) return
    const focused = document.activeElement?.dataset.key
    learn.topic ? drawPath() : drawPaths()
    if (focused) (document.querySelector(`[data-key="${CSS.escape(focused)}"]`) ?? $('title')).focus({ preventScroll: true })
  },
}
const learnKey = () => JSON.stringify([learn.topic, Object.entries(state.actions.paths).map(([id, p]) => [id, onPath(p).map(v => [v.id, isWatched(v.id)])]),
  state.actions.started.map(v => v.id), learn.topic ? '' : [state.settings.picks, state.topics.map(t => [t.id, Boolean(t.count)])]])

// All paths

function openPath(id) {
  place.push({ view: 'learn', path: id })
  say('')
  draw()
  scrollTo(0, 0)
  $('title').focus({ preventScroll: true })
}

function drawPaths() {
  learn.drawn = learnKey()
  $('title').textContent = 'Learn'
  const { paths } = state.actions, topics = state.topics.filter(t => !t.section && (t.count || paths[t.id]))
  const begun = topics.filter(t => paths[t.id]), picked = topics.filter(t => !paths[t.id] && state.settings.picks.includes(t.id)), others = topics.filter(t => !begun.includes(t) && !picked.includes(t))
  const row = (name, items) => items.length && h('section', { class: 'paths' }, h('h2', {}, name), h('ul', {}, items.map(pathSleeve)))
  $('view').replaceChildren(h('p', { class: 'intro' }, 'Pick a topic to get its videos in an order that makes sense: the basics first, then further. Deepcut remembers where you are.'),
    ...[row('Your paths', begun), row('From your topics', picked), row('Other topics', others)].filter(Boolean),
    ...(topics.length ? [] : [emptyState('No videos to learn from yet.', comingWords(), 'Pick topics', () => show('topics'))]))
}

/** A topic as a record. The further you are on its path, the further the record is out. */
function pathSleeve(topic) {
  const path = state.actions.paths[topic.id], all = path ? onPath(path).length : 0, done = path ? doneOn(path) : 0
  const isInked = path || state.settings.picks.includes(topic.id)
  const words = !path ? 'Not started' : done === all ? `All ${all} watched` : `${done} of ${all} watched`
  const node = h('button', { type: 'button', class: `album ${isInked ? `ink-${inkOf(topic.id)}` : 'no-ink'}`, 'data-key': 'path-' + topic.id, onclick: () => openPath(topic.id) },
    h('span', { class: 'tile' }, h('span', { class: 'disc' }), h('span', { class: 'sleeve' }, h('b', {}, topic.name))), h('span', { class: 'sr' }, '. '), h('span', { class: 'how-far' }, words))
  node.querySelector('.tile').style.setProperty('--depth', all ? (done / all).toFixed(3) : 0)
  return h('li', {}, node)
}

// One path

async function drawPath() {
  const id = learn.topic, topic = topicOf(id)
  $('title').textContent = topic.name
  document.title = `${topic.name}, Deepcut`
  document.body.dataset.screen = 'path'
  document.body.className = `band ink-${inkOf(id)}`
  const path = state.actions.paths[id] ?? learn.draft
  if (path) return path.steps.length ? fillPath(topic, path) : $('view').replaceChildren(pathTop('There is not enough here yet.'), emptyState('No path for this topic yet.', topic.count ? 'None of its videos fits a step. That can change as the library grows.' : comingWords(), 'All paths', () => show('learn')))
  learn.drawn = learnKey()
  $('view').replaceChildren(pathTop('Putting the videos in order.'))
  try {
    const videos = await pathVideos(id)
    if (state.view !== 'learn' || learn.topic !== id || state.actions.paths[id]) return
    learn.draft = buildPath(id, freshOnes(videos))
    drawPath()
  } catch (error) {
    if (state.view === 'learn' && learn.topic === id) $('view').replaceChildren(pathTop('From the basics to advanced.'), problem(error, drawPath))
  }
}

const pathTop = (words, track) => h('div', { class: 'about-section' }, h('p', {}, words), track)

function fillPath(topic, path) {
  learn.drawn = learnKey()
  const isBegun = Boolean(state.actions.paths[topic.id]), all = onPath(path), done = doneOn(path), next = all.find(v => !isWatched(v.id))
  const left = all.filter(v => !isWatched(v.id)).reduce((sum, v) => sum + v.secs, 0), missing = missingSteps(topic.id, path)
  const words = !next ? `You watched all ${all.length} videos.` : done ? `${done} of ${all.length} watched. About ${longTime(left)} to go.` : `${count(all.length, 'video')}, about ${longTime(left)}, from the basics to advanced.`
  const track = h('div', { class: 'track', 'aria-hidden': 'true' }, path.steps.map(s => h('span', {}, s.videos.map(v => h('i', { class: isWatched(v.id) ? 'on' : v === next ? 'next' : '' })))))
  const begin = () => { if (!state.actions.paths[topic.id]) keepPath(topic.id, path) }
  $('view').replaceChildren(pathTop(words, track), h('ul', { class: 'grid lead' }, next ? nextUp(topic, path, next, begin) : ''),
    h('ol', { class: 'steps' }, path.steps.map((step, i) => pathStep(topic, path, step, i, next, begin))),
    missing.length ? h('p', { class: 'about' }, `The library has no video yet for ${missing.length > 1 ? 'these steps' : 'this step'}: ${listWords(missing)}.`) : '',
    h('div', { class: 'acts path-acts' }, button('All paths', () => show('learn')),
      isBegun ? [button('Look for better videos', () => renewPath(topic, path), { 'data-key': 'renew' }), button('Leave this path', () => leavePath(topic, path), { 'data-key': 'leave' })]
        : button('Keep this path', () => { begin(); say('Kept. It stays like this while new videos come in.'); screens.learn.update() }, { 'data-key': 'renew' })))
}

/** Opening a video starts the path, so that it is still the same one after coming back. */
const starts = (begin, node) => { for (const kind of ['click', 'auxclick']) node.addEventListener(kind, event => { if (event.target.closest('a')) begin() }, true); return node }

const pathMeta = v => h('p', { class: 'meta' }, h('span', { class: 'sr' }, `Length ${clock(v.secs)}. `), v.channel && h('bdi', {}, v.channel), [v.channel && ', ', [viewCount(v.views), age(v.published_at)].filter(Boolean).join(', ')].filter(Boolean).join(''))

function pathActs(topic, path, v, begin, where) {
  const isDone = isWatched(v.id)
  const finish = button(named('Finished', 'done'), () => { begin(); change('watched', [v.id, !isDone]); markCards(); isDone ? say('') : askTaste(v) },
    { 'aria-pressed': String(isDone), 'aria-label': `Finished: ${v.title}`, title: 'Finished', 'data-key': `${where}done-${v.id}` })
  return [finish, !isDone && button(named('Another video', 'swap'), () => swapOnPath(topic, v), { 'aria-label': `Another video instead of ${v.title}`, title: 'Another video for this step', 'data-key': `${where}swap-${v.id}` })]
}

function nextUp(topic, path, v, begin) {
  const step = path.steps.find(s => s.videos.includes(v))
  return starts(begin, h('li', {}, h('article', {}, tile(v, { large: true }), h('h2', {}, h('a', { ...linkTo(v), dir: 'auto' }, v.title)), pathMeta(v),
    h('p', { class: 'why' }, h('b', {}, `${isStarted(v.id) ? 'Go on with' : 'Next'}: ${step.name}.`), ' ', stepsOf(topic.id).find(s => s.name === step.name)?.about ?? ''),
    h('div', { class: 'acts' }, h('a', { class: 'watch', ...linkTo(v), 'aria-label': 'Play: ' + v.title }, icon('play'), 'Play'), pathActs(topic, path, v, begin, 'next-')))))
}

function pathStep(topic, path, step, i, next, begin) {
  const isDone = step.videos.every(v => isWatched(v.id))
  return h('li', { class: isDone ? 'done' : '' }, h('div', { class: 'step-name' }, h('h2', {}, h('span', {}, `${i + 1}. `), step.name),
    h('p', {}, stepsOf(topic.id).find(s => s.name === step.name)?.about ?? '')),
    h('ul', {}, step.videos.map(v => starts(begin, h('li', { class: isWatched(v.id) ? 'watched' : '', 'aria-current': v === next ? 'step' : undefined }, tile(v),
      h('div', {}, h('h3', {}, h('a', { ...linkTo(v), dir: 'auto' }, v.title)), pathMeta(v), h('p', { class: 'because' }, [isWatched(v.id) ? 'Watched' : isStarted(v.id) ? 'Started' : '', pathReason(topic.id, step.name, v)].filter(Boolean).join('. ') + '.'),
        h('div', { class: 'acts' }, pathActs(topic, path, v, begin, ''))))))))
}

async function swapOnPath(topic, video) {
  try {
    const videos = freshOnes(await pathVideos(topic.id)), path = state.actions.paths[topic.id] ?? learn.draft
    const changed = path && swapVideo(topic.id, path, video.id, videos)
    if (!changed) return say('The library has no other video for this step yet.')
    keepPath(topic.id, changed)
    screens.learn.update()
    say('Changed to another video.', { actions: [['Undo', () => { keepPath(topic.id, path); screens.learn.update() }]] })
  } catch (error) { failed(error, true) }
}

async function renewPath(topic, path) {
  try {
    const changed = buildPath(topic.id, freshOnes(await pathVideos(topic.id)), { old: path, isKept: v => isWatched(v.id) || isStarted(v.id) })
    const before = new Set(onPath(path).map(v => v.id)), fresh = onPath(changed).filter(v => !before.has(v.id)).length
    if (!fresh) return say('Nothing better in the library right now. What you have stays.')
    keepPath(topic.id, changed)
    screens.learn.update()
    say(`${count(fresh, 'new video')} on this path. What you watched or started stays.`, { actions: [['Undo', () => { keepPath(topic.id, path); screens.learn.update() }]] })
  } catch (error) { failed(error, true) }
}

function leavePath(topic, path) {
  keepPath(topic.id, null)
  show('learn')
  say(`You left ${topic.name}. What you watched stays marked.`, { actions: [['Undo', () => { keepPath(topic.id, path); openPath(topic.id) }]] })
}
