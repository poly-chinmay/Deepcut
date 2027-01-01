// Pure functions: which videos to show, and how to word them.

const LENGTHS = {
  any: { test: () => true },
  short: { test: s => s < 1200, words: 'under 20 minutes' },
  middle: { test: s => s >= 1200 && s <= 3600, words: 'between 20 and 60 minutes' },
  long: { test: s => s > 3600, words: 'over an hour' },
}

/** Takes one video from each picked topic in turn, so no topic crowds out the others. */
function mix(feeds, picks, ratings, length) {
  const queues = picks.filter(id => feeds[id]).map(topic => feeds[topic].videos
    .filter(v => ratings[v.id]?.good !== false && LENGTHS[length].test(v.secs))
    .map(v => ({ ...v, topic, at: feeds[topic].at })))
  const deck = [], seen = new Set()
  while (queues.some(q => q.length)) {
    for (const queue of queues) {
      let video = queue.shift()
      while (video && seen.has(video.id)) video = queue.shift()
      if (video) { seen.add(video.id); deck.push(video) }
    }
  }
  return deck
}

function clock(secs) {
  const two = n => String(n).padStart(2, '0')
  const hours = Math.floor(secs / 3600), mins = Math.floor(secs / 60) % 60
  return (hours ? hours + ':' + two(mins) : mins) + ':' + two(Math.floor(secs % 60))
}

function viewCount(n) {
  if (typeof n !== 'number') return ''
  return new Intl.NumberFormat('en', { notation: 'compact' }).format(n) + (n === 1 ? ' view' : ' views')
}

const UNITS = { y: ['year', 365], mo: ['month', 30.4], w: ['week', 7], d: ['day', 1], h: ['hour', 1 / 24] }

/** YouTube writes "3mo ago" or "Streamed 2y ago". That was true when the page was read, so add the days since (at). */
function age(published, at) {
  return String(published ?? '').replace(/(\d+) ?(h|d|w|mo|y)[a-z]* ago$/, (_, n, unit) => {
    const since = at ? Date.now() / 86400000 - at / 86400 : 0
    if (since >= 1) {
      const days = n * UNITS[unit][1] + since
      unit = Object.keys(UNITS).find(u => days >= UNITS[u][1])
      n = Math.floor(days / UNITS[unit][1])
    }
    return `${n} ${UNITS[unit][0]}${Number(n) === 1 ? '' : 's'} ago`
  })
}

function listWords(items) {
  return items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1)
}

/** Turns the ranker's short phrases into one sentence. */
function sentence(phrases) {
  let reasons = (Array.isArray(phrases) ? phrases : [phrases]).filter(p => p && typeof p === 'string')
  // Nearly every video matches the topic, so say that only when there is little else to say.
  const others = reasons.filter(p => !p.startsWith('topic is in'))
  if (others.length > 1) reasons = others
  const clauses = reasons.map(p => p
    .replace(/^topic is in the (title|description)$/, 'has a word for this topic in its $1')
    .replace(/^under (?=.* views$)/, 'has under ')
    .replace(/^found in/, 'was found in')
    .replace(/^shares (".*") with/, 'has $1 in its title, like')
    .replace(/^(?=from a|a |\d+ minutes)/, 'is '))
  return clauses.length ? `It ${listWords(clauses)}.` : ''
}
