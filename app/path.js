// Puts the videos of a topic in an order to learn from. Pure functions: nothing here draws or loads.
//
// A video goes to the step whose words are in its title. In each step the best few win: the engine's score, nearer to the
// level of the step, not too long, and from different channels. A title is all there is to judge by, so it can be wrong.

const PER_STEP = 2, PER_STEP_ANY = 3
const INTRO = pathWords('introduction, intro, beginner, beginners, basics, basic, fundamentals, explained, what is, what are, 101, crash course, getting started, first, for everyone, overview, zero to, simple, simply, made easy')
const ADVANCED = pathWords('advanced, deep dive, internals, in-depth, paper, research, colloquium, seminar, phd, optimiz*, production, at scale, state of the art, theorem, proof, expert, masterclass')
/** Enough to start a path with a video that fits no step. "Explained" alone is not. */
const SURE_INTRO = pathWords('introduction to, intro to, introduction, beginner, beginners, basics, fundamentals, 101, crash course')
/** "Lecture 3", "Part 2", "#4" or "Ep. 5" */
const NUMBERED = /(?:\b(?:lecture|lec|part|episode|ep|lesson|chapter|ch|week|video)[\s.:-]*|#)0*(\d{1,3})\b/i

const foldTitle = text => String(text ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[’‘]/g, "'").toLowerCase()

/** "a, b + c, d*, e!" as a function: the words of it that are in a folded title, those with ! first and then the longest. */
function pathWords(text) {
  const one = word => {
    const isStart = word.endsWith('*'), plain = (isStart ? word.slice(0, -1) : word).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return new RegExp(`(?<![\\p{L}\\p{N}])${plain}${isStart ? '' : '(?![\\p{L}\\p{N}])'}`, 'u')
  }
  const all = text.split(',').map(w => w.trim()).filter(Boolean).map(w => ({ isSure: w.endsWith('!'), w: w.replace(/!$/, '') }))
    .map(({ w, isSure }) => ({ word: w.replace('*', ''), size: w.length + (isSure ? 100 : 0), tests: w.split(' + ').map(one) })).sort((a, b) => b.size - a.size)
  return title => all.filter(({ tests }) => tests.every(t => t.test(title))).map(({ word, size }) => ({ word, size }))
}

/** From -1, for beginners, to 1, advanced. 0 when the title does not say. */
function levelOf(video) {
  if (typeof video.level === 'number') return Math.max(-1, Math.min(1, video.level))     // better than a guess: see docs/architecture.md
  const title = foldTitle(video.title), n = partOf(video)
  const level = (INTRO(title).length && !isLate(video) ? -.7 : 0) + (ADVANCED(title).length ? .7 : 0) + (n === null ? 0 : n <= 2 ? -.3 : n >= 8 ? .3 : 0)
  return Math.max(-1, Math.min(1, level))
}
const partOf = video => { const found = NUMBERED.exec(video.title); return found ? Number(found[1]) : null }

/** Lecture 15 of "Intro to Database Systems" is not an introduction: those words are the name of the course. */
const isLate = video => partOf(video) > 3

/** The steps of a topic: [{name, about, words}]. */
const stepsOf = topicId => (Object.hasOwn(PATH_STEPS, topicId) ? PATH_STEPS[topicId] : ANY_STEPS).map(([name, about, words]) => ({ name, about, find: pathWords(words) }))

/** The place of the step that a video belongs to, or -1. The longest words win: "query optimizer" says more than "database". */
function stepFor(video, steps, isAny) {
  const level = levelOf(video)
  if (isAny) return level < 0 ? 0 : level > 0 || video.secs >= 3600 ? 2 : 1
  const title = foldTitle(video.title)
  let best = -1, size = 0
  steps.forEach(({ find }, i) => {
    const n = find(title)[0]?.size ?? 0
    if (n > size || (n && best === 0 && isLate(video))) { best = i; size = n }
  })
  return best < 0 && level <= -.7 && SURE_INTRO(title).length ? 0 : best
}

/** How well a video fits its step. used: how many videos of each channel the path has already. */
function fitOf(video, place, used) {
  const level = levelOf(video), wanted = place * 2 - 1, n = partOf(video), minutes = video.secs / 60
  const isOther = (video.title.match(/\p{L}/gu) ?? []).filter(c => !/\p{Script=Latin}/u.test(c)).length > 3
  return video.score - .3 * Math.abs(level - wanted)
    - .2 * (video.parts?.depth ?? 0) * (1 - place)          // the engine likes 45 minutes or longer; a first video can be short
    - (minutes > 180 ? .5 : minutes > 100 ? .2 : 0)
    - (n > 1 ? /\bpart\b/i.test(video.title) ? .25 : .12 : 0)                                     // the middle of a series is a hard place to start
    - .15 * (used.get(video.channel) ?? 0) - (isOther ? .4 : 0)
}

/**
 * The path for a topic: {steps: [{name, videos}], out}.
 * videos: what api.path gives. old: an earlier path; its videos that isKept() stay. out: ids the user swapped away.
 */
function buildPath(topicId, videos, { old, isKept = () => false } = {}) {
  const isAny = !Object.hasOwn(PATH_STEPS, topicId), steps = stepsOf(topicId), out = old?.out ?? [], used = new Map(), size = isAny ? PER_STEP_ANY : PER_STEP
  const count = v => used.set(v.channel, (used.get(v.channel) ?? 0) + 1)
  const kept = (old?.steps ?? []).map(s => ({ name: s.name, videos: s.videos.filter(isKept) })).filter(s => s.videos.length)
  const taken = new Set([...out, ...kept.flatMap(s => s.videos.map(v => v.id))])
  for (const s of kept) s.videos.forEach(count)
  const byStep = steps.map(() => [])
  for (const v of videos) { const i = taken.has(v.id) ? -1 : stepFor(v, steps, isAny); if (i >= 0) byStep[i].push(v) }
  const built = steps.map(({ name }, i) => {
    const chosen = [...kept.find(s => s.name === name)?.videos ?? []], free = byStep[i], place = steps.length > 1 ? i / (steps.length - 1) : 0
    while (chosen.length < size && free.length) {
      const fits = free.map(v => fitOf(v, place, used)), best = fits.indexOf(Math.max(...fits))
      const [video] = free.splice(best, 1)
      chosen.push(video)
      count(video)
    }
    return { name, videos: inOrder(chosen) }
  })
  // Steps can get other names in a later version. What was watched under an old name stays in the path.
  const gone = kept.filter(s => !steps.some(({ name }) => name === s.name))
  return { steps: [...gone, ...built].filter(s => s.videos.length), out }
}

/** Easier first. Parts of one series stay in their own order, and among equals the shorter one comes first. */
function inOrder(videos) {
  return [...videos].sort((a, b) => a.channel === b.channel && partOf(a) !== null && partOf(b) !== null && partOf(a) !== partOf(b) ? partOf(a) - partOf(b)
    : levelOf(a) - levelOf(b) || a.secs - b.secs)
}

/** The path with another video in the place of one, or null when the library has no other for that step. */
function swapVideo(topicId, path, id, videos) {
  const isAny = !Object.hasOwn(PATH_STEPS, topicId), steps = stepsOf(topicId), step = path.steps.find(s => s.videos.some(v => v.id === id))
  const i = steps.findIndex(s => s.name === step?.name), used = new Map()
  if (i < 0) return null
  const there = path.steps.flatMap(s => s.videos), out = [...path.out, id], taken = new Set([...out, ...there.map(v => v.id)])
  for (const v of there) if (v.id !== id) used.set(v.channel, (used.get(v.channel) ?? 0) + 1)
  const place = i / (steps.length - 1)
  const [next] = videos.filter(v => !taken.has(v.id) && stepFor(v, steps, isAny) === i).map(v => [fitOf(v, place, used), v]).sort((a, b) => b[0] - a[0]).map(([, v]) => v)
  return next ? { steps: path.steps.map(s => s === step ? { ...s, videos: s.videos.map(v => v.id === id ? next : v) } : s), out } : null
}

/** Names of steps that have no video yet. */
const missingSteps = (topicId, path) => stepsOf(topicId).map(s => s.name).filter(name => !path.steps.some(s => s.name === name))

/** Why a video is where it is, in one honest sentence: all of it comes from the title. */
function pathReason(topicId, step, video) {
  const title = foldTitle(video.title), level = levelOf(video), n = partOf(video)
  const word = stepsOf(topicId).find(s => s.name === step)?.find(title)[0]?.word.replace(' + ', ' and ')
  return [level <= -.5 && SURE_INTRO(title).length && 'Sounds like an introduction', level >= .5 && 'Sounds advanced', word && `“${word}” is in the title`, n > 1 && `part ${n} of a series`]
    .filter(Boolean).join(', ').replace(/^./, c => c.toUpperCase())
}
