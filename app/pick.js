// Chooses tonight's record. Pure functions: ranked feeds and earlier nights in, one video out.
//
// The feed's score says how good a video is for its topic. One pick a night asks for more: it has to stand on its own, fit an
// evening, and not repeat last week. So judge() adds a few small numbers to the score, and each can be read in `judged`.

const SITTING = [900, 5400]                  // seconds that suit one evening, when no length is chosen
const WEIGHT = {
  pitch: -.15,                               // it mostly shows or sells something
  standing: .06,                             // it did better or worse than its channel usually does
  rest: -.2,                                 // its topic was last night's; half of that the night before, and so on
  channel: -.15,                             // its channel was among the last 10 picks
  alike: -.3,                                // times the share of title words it has in common with a recent pick
  topics: .1, lengths: .05,                  // what earlier nights taught, at most this much up or down
}

// Titles

const isYear = n => n >= 1900 && n <= 2100
const UNIT = /\b(part|pt|lecture|lec|episode|ep|session|chapter|ch|week|day|module|unit|lesson|class|video|series|vol|volume)s?(?:[\s.#-]{0,3}(\d+(?:\.\d+)?)(?![\d.]*[a-z])|\s+([ivx]+)\b)/gi
const COUNTED = [
  /^\s*#?(\d{1,3})(?:\s*[-–—:|]|\.\s)/,      // 19 - Optimizers
  /\b(\d{1,2}) of \d{1,2}\b/i,               // 2 of 11
  /\((\d{1,2})\)\s*(?:[:|–—-]|$)/,           // Inference (12): Reward models
  /\s[-–—]\s?(\d{1,2})\s*$/,                 // Compiler design -18
  /[a-z]\s(?:[-–—]\s)?(\d{1,2})\s[-–—]\s/i,  // Graphics 17 - Shaders, An OS - 2 - Reading
  /(?<!apollo|voyager|gemini|pioneer|python|java|postgres|postgresql|windows|linux|top)\s(\d{1,2}):\s/i,    // From scratch 5: Scaling
  /(?<![\d:.,-])\b(0\d{1,2})\b(?![:.,-])/,     // Source dive 005
  /\b(\d{1,2}\.\d{1,2})\s*[:–—-]/,           // Distributed systems 6.2: Raft
]
/** Whether a title says that other videos come before this one. The first of a series is fine, and so is a late podcast episode. */
function isLaterPart(title) {
  const isLater = n => !/^(0*[01](\.0?[01])?|i)$/i.test(n) && !isYear(+n)
  const numbers = [...title.matchAll(UNIT)].filter(m => !(/^ep/i.test(m[1]) && +m[2] > 20)).map(m => m[2] ?? m[3])
  const tag = title.match(/(?:^|[\s(])#(\d{1,3})\b/)?.[1]
  if (tag && +tag <= 30) numbers.push(tag)
  // "Part 1 of 3" and "3.1, part 1" name a first part: what the words say wins over other numbers.
  if (!numbers.length) numbers.push(...COUNTED.map(shape => title.match(shape)?.[1]).filter(Boolean))
  return numbers.some(isLater) || /(?<![Ww]ar|WAR)\s(II|III|IV|VI{0,3})(?=\s*(?:$|[(:|–—-]))/.test(title)
}

/** Whether a title sounds like a product demo, an announcement or a question round, more than a video to spend an evening on. */
const isPitch = title => /\b(demo|for sale|announce(s|d|ment)?|introducing|launch(es|ed)?|webinar|promo|trailer|teaser|ama|q ?& ?a|live ?stream|unboxing|asmr|all[- ]hands)\b/i.test(title)

const telling = title => new Set(title.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? [])
function alike(a, b) {
  const [x, y] = [telling(a), telling(b)], common = [...x].filter(w => y.has(w)).length
  return common / (Math.min(x.size, y.size) || 1)
}

// Earlier nights

const sizeOf = secs => secs < 1800 ? 'short' : secs < 3600 ? 'medium' : 'long'
/** What earlier nights say about topics and lengths: {topics: {id: -1..1}, lengths: {size: -1..1}}. outcome(pick): -1..1. */
function lessons(nights, outcome) {
  const sums = { topics: {}, lengths: {} }
  for (const { picks } of nights) picks.forEach((p, i) => {
    const said = i < picks.length - 1 ? -.5 : outcome(p)        // the earlier of two was swapped away
    for (const [kind, key] of [['topics', p.topic], ['lengths', sizeOf(p.secs)]]) {
      const row = sums[kind][key] ??= [0, 0]
      row[0] += said
      row[1]++
    }
  })
  // Three imaginary neutral nights, so one good or bad evening moves little.
  for (const kind of Object.values(sums)) for (const key in kind) kind[key] = kind[key][0] / (kind[key][1] + 3)
  return sums
}

// Choosing

/** How often a video is played, compared with what its channel usually gets: -1 to 1, 0 when that isn't known. */
function standing(v, now = Date.now() / 1000) {
  if (!v.usual || !v.views) return 0
  const x = Math.max(-1, Math.min(1, Math.log2(v.views / v.usual) / 3))
  return x < 0 && now - v.published_at < 90 * 86400 ? 0 : x     // a new video has not had its views yet
}

/** The numbers that are added to the feed's score. */
function judge(v, used, learned, now) {
  const last = used.findIndex(p => p.topic === v.topic), recent = used.slice(0, 10)
  return {
    pitch: isPitch(v.title) ? WEIGHT.pitch : 0,
    standing: WEIGHT.standing * standing(v, now),
    rest: last < 0 ? 0 : WEIGHT.rest / 2 ** last,
    channel: v.channel_id && recent.some(p => p.channel_id === v.channel_id) ? WEIGHT.channel : 0,
    alike: WEIGHT.alike * Math.max(0, ...recent.map(p => alike(v.title, p.title))),
    topics: WEIGHT.topics * (learned.topics[v.topic] ?? 0),
    lengths: WEIGHT.lengths * (learned.lengths[sizeOf(v.secs)] ?? 0),
  }
}

/** The best video for one night, or undefined. nights: the earlier picks, newest first. */
function chooseRecord(feeds, topics, nights, { length = 'any', isFree = () => true, outcome = () => 0, now } = {}) {
  const used = nights.flatMap(n => [...n.picks].reverse()), ids = new Set(used.map(p => p.id)), learned = lessons(nights, outcome)
  const best = new Map()
  for (const topic of topics) (feeds[topic] ?? []).forEach((v, i) => {
    if (ids.has(v.id) || !isFree(v)) return
    const judged = judge({ ...v, topic }, used, learned, now), worth = Object.values(judged).reduce((sum, x) => sum + x, v.score)
    if (!(best.get(v.id)?.worth >= worth)) best.set(v.id, { ...v, topic, place: i + 1, judged, worth })
  })
  const pool = [...best.values()].sort((a, b) => b.worth - a.worth || (a.id < b.id ? -1 : 1))
  const suits = length === 'any' ? v => v.secs >= SITTING[0] && v.secs <= SITTING[1] : v => LENGTHS[length].test(v.secs)
  const whole = v => !isLaterPart(v.title)
  return pool.find(v => whole(v) && suits(v)) ?? pool.find(whole) ?? pool[0]
}
