// Pure functions: which videos to show, and how to word them.

const LENGTHS = {
  any: { test: () => true },
  short: { test: s => s < 1200, words: 'under 20 minutes' },
  middle: { test: s => s >= 1200 && s <= 3600, words: 'between 20 and 60 minutes' },
  long: { test: s => s > 3600, words: 'over an hour' },
}

/** Takes one video from each picked topic in turn, so no topic crowds out the others. */
function mix(feeds, picks, isShown) {
  const queues = picks.filter(id => feeds[id]).map(topic => feeds[topic].filter(isShown).map(v => ({ ...v, topic })))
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

const count = (n, one, many = one + 's') => `${n.toLocaleString('en')} ${n === 1 ? one : many}`

function viewCount(n) {
  return typeof n === 'number' ? new Intl.NumberFormat('en', { notation: 'compact' }).format(n) + (n === 1 ? ' view' : ' views') : ''
}

/** The date is an estimate from YouTube's "3 months ago", so it is worded as roughly as YouTube does. */
function age(publishedAt) {
  if (typeof publishedAt !== 'number') return ''
  const days = Math.max(0, Date.now() / 1000 - publishedAt) / 86400 + .01
  for (const [unit, size] of [['year', 365], ['month', 30.4], ['week', 7], ['day', 1]])
    if (days >= size) return count(Math.floor(days / size), unit) + ' ago'
  return 'today'
}

/** A clock time today, otherwise with the day. */
function when(at) {
  const date = new Date(at * 1000), isToday = date.toDateString() === new Date().toDateString()
  return date.toLocaleString([], { hour: 'numeric', minute: '2-digit', ...(!isToday && { weekday: 'short', day: 'numeric', month: 'short' }) })
}

function listWords(items) {
  return items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1)
}

function shortList(words) {
  return words.length > 3 ? `${words.slice(0, 2).join(', ')} and ${words.length - 2} more` : listWords(words)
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
    .replace(/^(?=from a|on a|a |\d+ minutes)/, 'is '))
  return clauses.length ? `It ${listWords(clauses)}.` : ''
}
