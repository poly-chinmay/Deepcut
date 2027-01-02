// The same methods as api.js, without a server: the engine runs here, and what the user does stays in this browser.
// window.DEEPCUT_LIBRARY is data/library.json plus `topics` (server/topics.json).
// window.DEEPCUT_ENGINE can hold engine.wasm as base64, and window.loadEngine the function from engine.js.

const demoApi = (() => {
  const library = window.DEEPCUT_LIBRARY
  if (!library) return null
  const SIDE = 5, ENOUGH = 8, ROUNDS = 4000
  const DEFAULTS = { match: .35, found: .25, niche: .25, lasting: .15, depth: .2, hype: -.3, niche_views: 8000, min_secs: 480, max_views: 100000 }   // as in server/rank.py
  const refuse = (status, message) => { throw Object.assign(new Error(message), { status }) }

  const videos = new Map(library.videos.map(v => [v.id, { ...v, channel_id: v.channel_id ?? (v.channel ? 'name:' + v.channel : null) }]))     // as in server/library.py
  // It opens on a full feed: a visitor should see what this does before being asked for anything.
  const PICKS = ['ai-agents', 'databases', 'history-of-technology'].filter(id => library.topics.some(t => t.id === id))
  const load = () => ({ settings: { picks: PICKS, length: 'any', tuning: {}, onboarded: PICKS.length > 0 }, ratings: {}, saved: [], started: [], shown: {}, watched: [], channels: {}, nights: [], paths: {}, custom: [], tests: [],
    ...store.get('demo', isObject, {}) })
  const today = () => { const now = new Date(); return Math.round(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000) }
  let me = load()
  addEventListener('storage', event => { if (event.key === 'deepcut.demo') me = load() })     // another tab changed it
  const keep = () => { store.set('demo', me); return { ok: true } }
  const allTopics = () => [...library.topics, ...me.custom]

  // The engine

  let engine
  const getEngine = () => engine ??= (async () => {
    const load = window.loadEngine ?? (await import('./engine.js')).loadEngine
    return load(window.DEEPCUT_ENGINE ? Uint8Array.from(atob(window.DEEPCUT_ENGINE), c => c.charCodeAt(0)) : 'engine.wasm')
  })()

  /** topicId -> Map(videoId -> {ranks, channel}), as Library.rank_input makes it. */
  const hits = new Map(library.topics.map(t => [t.id, new Map()]))
  const channelTopics = new Map(library.channels.map(c => [c.id, c.topics.map(t => t.id)]))
  const hit = (topic, id) => {
    const found = hits.get(topic)
    if (!found?.has(id)) found?.set(id, { ranks: [], channel: false })
    return found?.get(id) ?? {}
  }
  for (const s of library.searches) s.ids.forEach((id, rank) => hit(s.topic, id).ranks?.push(rank))
  for (const v of videos.values()) for (const topic of channelTopics.get(v.channel_id) ?? []) hit(topic, v.id).channel = true
  // A topic made here has no searches of its own, so every video is a candidate and the engine keeps what matches.
  const hitsFor = topic => hits.get(topic.id) ?? new Map([...videos.keys()].map(id => [id, { ranks: [], channel: false }]))

  const rated = () => Object.entries(me.ratings).filter(([id]) => videos.has(id))
  const personal = () => ({
    ratings: Object.fromEntries(rated().map(([id, r]) => { const { title, channel, secs } = videos.get(id); return [id, { good: r.good, title, channel, secs }] })),
    // As habits() in server/library.py, but without fading, because the demo keeps no times.
    habits: Object.fromEntries([...me.started.map(id => [id, .2]), ...me.saved.map(id => [id, .4]), ...me.watched.map(id => [id, .4])].filter(([id]) => videos.has(id) && !me.ratings[id])
      .map(([id, weight]) => { const { title, channel, secs } = videos.get(id); return [id, { weight, title, channel, secs }] })),
    watched: [...me.watched, ...me.started], tuning: me.settings.tuning,
    seen: Object.fromEntries(Object.entries(me.shown).map(([id, days]) => [id, days.filter(day => day < today() && day >= today() - 30).length]).filter(([, n]) => n)),
    follow: Object.keys(me.channels).filter(id => me.channels[id].rule === 'follow'),
    block: Object.keys(me.channels).filter(id => me.channels[id].rule === 'block'),
  })
  /** What the videos of a channel usually get, as usual_views() in server/library.py. */
  const usual = new Map(), perChannel = new Map()
  for (const v of videos.values()) if (v.channel_id && v.views) perChannel.set(v.channel_id, [...perChannel.get(v.channel_id) ?? [], v.views])
  for (const [id, n] of perChannel) if (n.length >= 8) { n.sort((a, b) => a - b); usual.set(id, Math.floor((n[(n.length - 1) >> 1] + n[n.length >> 1]) / 2)) }
  async function rank(topics, { n = 60, mine = {}, isCandidate = () => true } = {}) {
    const found = new Map()
    for (const topic of topics) for (const [id, h] of hitsFor(topic)) if (isCandidate(id, h)) found.set(id, { ...found.get(id), [topic.id]: h })
    const list = [...found].filter(([id]) => videos.has(id)).map(([id, hits]) => ({ ...videos.get(id), hits }))
    const now = Math.floor(Date.now() / 3600000) * 3600
    // Topics with the same tuning of their own go in one request, as in server/engine.py.
    const groups = new Map(), key = t => JSON.stringify(t.tuning ?? {}), feeds = {}
    for (const t of topics) groups.set(key(t), [...groups.get(key(t)) ?? [], t])
    let answer
    for (const [own, group] of groups.size ? groups : [['{}', []]]) {
      const ids = group.map(t => t.id)
      answer = (await getEngine()).rank({ now, n, per_channel: 3, ...mine, tuning: { ...mine.tuning, ...JSON.parse(own) },
        topics: group.map(({ id, terms, by_channel, avoid, max_secs }) => ({ id, terms, by_channel, avoid, max_secs })), videos: list.filter(v => ids.some(id => v.hits[id])) })
      Object.assign(feeds, answer.feeds)
    }
    return { ...answer, feeds }
  }

  // Helpers for topics and search

  const fold = text => String(text ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  const topicOfVideo = v => [...hits].map(([topic, found]) => [topic, found.get(v.id)?.ranks.length ?? -1]).sort((a, b) => b[1] - a[1]).find(([, n]) => n >= 0)?.[0] ?? null
  const withTopic = v => ({ ...v, topic: topicOfVideo(v) })
  const forms = word => [...new Set([word, word.replace(/s$/, ''), word.replace(/s$/, '') + 's'])]
  const STOP = new Set('a an the and or of in on at to for from by with how what why is are'.split(' '))

  // The taste test, as in server/tastetest.py

  const result = ({ id, topic, name, at, sides, answers, videos: shown }) => {
    const side = ids => ({ would_watch: ids.filter(v => answers[v]).length, of: ids.length })
    return { id, topic, name, at, deepcut: side(sides.deepcut), youtube: side(sides.youtube),
      videos: shown.map(id => ({ ...videos.get(id), answer: answers[id], sources: Object.keys(sides).filter(s => sides[s].includes(id)) })) }
  }
  const finished = () => me.tests.filter(t => t.answers && t.videos.every(id => videos.has(id))).map(result)
  function overall(results) {
    const n = results.length, out = { sessions: n, needed: ENOUGH, interval: null, winner: null }
    if (!n) return { ...out, message: 'You have not finished a taste test yet.' }
    const rate = (side, of) => of.reduce((sum, r) => sum + r[side].would_watch, 0) / of.reduce((sum, r) => sum + r[side].of, 0)
    const gap = of => rate('deepcut', of) - rate('youtube', of)
    Object.assign(out, { deepcut: rate('deepcut', results), youtube: rate('youtube', results), difference: gap(results) })
    if (n < ENOUGH) return { ...out, message: `It is too early to tell. You have finished ${n} of the ${ENOUGH} tests it takes to say anything.` }
    // Answers within one test go together, so whole tests are resampled. Always the same draws, so the answer does not flicker.
    let seed = 1
    const random = () => (seed = seed * 48271 % 2147483647) / 2147483647
    const drawn = Array.from({ length: ROUNDS }, () => gap(results.map(() => results[Math.floor(random() * n)]))).sort((a, b) => a - b)
    // Widened for few tests, as wider() in server/tastetest.py explains.
    const z = 1.96, free = n - 1, middle = gap(results)
    const wider = (z + (z ** 3 + z) / (4 * free) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * free ** 2)) / z * Math.sqrt(n / free)
    const interval = [drawn[Math.floor(.025 * ROUNDS)], drawn[Math.floor(.975 * ROUNDS) - 1]].map(x => Math.max(-1, Math.min(1, middle + wider * (x - middle))))
    const winner = interval[1] - interval[0] < 1e-9 ? null : interval[0] > 1e-9 ? 'deepcut' : interval[1] < -1e-9 ? 'youtube' : null
    const more = (a, b) => `So far, you would watch more of ${a}’s picks than of ${b}’s. Chance alone is an unlikely explanation.`
    return { ...out, interval, winner, message: { deepcut: more('Deepcut', 'YouTube'), youtube: more('YouTube', 'Deepcut') }[winner] ?? 'No clear difference so far. What you see could be chance.' }
  }
  const publicTest = ({ id, topic, videos: ids }) => ({ id, topic, videos: ids.map(v => { const { id, title, channel } = videos.get(v); return { id, title, channel } }) })

  const fullPaths = () => Object.fromEntries(Object.entries(me.paths).map(([topic, p]) => [topic, { ...p,
    steps: p.steps.map(s => ({ ...s, videos: s.videos.filter(id => videos.has(id)).map(id => ({ ...videos.get(id), topic })) })).filter(s => s.videos.length) }]).filter(([, p]) => p.steps.length))

  return {
    demo: true,
    async state() {
      const topics = allTopics().map(t => ({ id: t.id, name: t.name, group: t.group, custom: Boolean(t.custom), section: t.section, about: t.about, count: t.count ?? hits.get(t.id).size, at: library.at ?? null }))
      return { version: 2, engine: 'Blood', topics, settings: me.settings, collector: null, counts: { videos: videos.size, channels: library.channels.length },
        actions: { ratings: Object.fromEntries(rated().map(([id, r]) => [id, r.good])), saved: me.saved.filter(id => videos.has(id)).map(id => withTopic(videos.get(id))), started: me.started.filter(id => videos.has(id)).map(id => withTopic(videos.get(id))), watched: me.watched, channels: me.channels, paths: fullPaths(),
          nights: me.nights.map(n => ({ ...n, picks: n.picks.filter(p => videos.has(p.id)).map(p => ({ ...videos.get(p.id), ...p })) })).filter(n => n.picks.length) } }
    },
    async feed(ids) {
      const { feeds } = await rank(allTopics().filter(t => ids.includes(t.id)), { mine: personal() })
      return { at: Date.now() / 1000, feeds: Object.fromEntries(Object.entries(feeds).map(([id, feed]) => [id, feed.map(v => ({ ...videos.get(v.id), usual: usual.get(videos.get(v.id).channel_id) ?? null, ...v }))])) }
    },
    // As get_path in server/server.py
    async pathVideos(id) {
      const topic = allTopics().find(t => t.id === id) ?? refuse(404, 'That topic doesn’t exist.')
      const { feeds } = await rank([topic], { n: 300, mine: { per_channel: 40, tuning: { niche: .1, max_views: 1e12 }, block: personal().block } })
      return { videos: feeds[id].map(({ id: v, score, parts }) => ({ ...videos.get(v), score, parts, topic: id })) }
    },
    async path(topic, path) { const { at } = me.paths[topic] ?? { at: Math.floor(Date.now() / 1000) }; delete me.paths[topic]; if (path) me.paths[topic] = { at, ...path }; return keep() },
    async find(text) {
      const words = fold(text).split(/\s+/).filter(Boolean), blocked = new Set(personal().block)
      const score = v => { const title = fold(v.title), rest = fold(v.channel + ' ' + v.snippet); return words.every(w => title.includes(w) || rest.includes(w)) ? 1 + words.filter(w => title.includes(w)).length : 0 }
      return { videos: words.length ? [...videos.values()].filter(v => !blocked.has(v.channel_id)).map(v => [score(v), v]).filter(([n]) => n).sort((a, b) => b[0] - a[0]).slice(0, 40).map(([, v]) => withTopic(v)) : [] }
    },
    /** As in server/ask.py. */
    async ask({ topics: ids, words, min, max }) {
      const mine = { ...personal(), per_channel: 1e4 }, fits = v => v.secs >= (min ?? 0) && v.secs <= (max ?? Infinity)
      const own = t => min < 480 ? { ...t, tuning: { ...t.tuning, min_secs: Math.min(min, 180) } } : t
      const cards = (feed, most) => feed.map(v => ({ ...videos.get(v.id), ...v })).filter(fits).slice(0, most)
      const { feeds } = await rank(allTopics().filter(t => ids.includes(t.id)).map(own), { n: 1e4, mine })
      // Words count from their start, as in the server's search.
      const parts = new Map([...videos.values()].map(v => [v.id, ' ' + fold([v.title, v.channel, v.snippet].join(' ')).replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ')]))
      const having = words.map(word => [word, [...videos.keys()].filter(id => fold(word).split(/[^\p{L}\p{M}\p{N}]+/u).every(w => parts.get(id).includes(' ' + w)))]), worth = new Map()
      for (const [, listed] of having) for (const id of listed) worth.set(id, (worth.get(id) ?? 0) + 1 / Math.log(2 + listed.length))
      const hits = new Map([...worth.keys()].map(id => videos.get(id)).filter(fits).map(v => [v.id, { ...v, hits: { found: { ranks: [], channel: true } } }]))
      const { min_secs } = own({}).tuning ?? {}
      const found = hits.size ? (await getEngine()).rank({ now: Math.floor(Date.now() / 3600000) * 3600, n: 1e4, ...mine, topics: [{ id: 'found', terms: [], by_channel: true }], videos: [...hits.values()],
        tuning: { ...mine.tuning, niche_views: 50000, max_views: 1e12, ...(min_secs !== undefined && { min_secs }) } }).feeds.found : []
      return { feeds: Object.fromEntries(Object.entries(feeds).map(([id, feed]) => [id, cards(feed, 200)])), found: cards(found, 1e4).sort((a, b) => worth.get(b.id) - worth.get(a.id)).slice(0, 100).map(withTopic),
        counts: Object.fromEntries(having.map(([word, listed]) => [word, listed.length])) }
    },
    async taste() {
      const { taste } = await rank([], { mine: personal() })
      return { taste, tuning: me.settings.tuning, defaults: DEFAULTS, ratings: rated().reverse().map(([id, r]) => ({ id, title: videos.get(id).title, channel: videos.get(id).channel, ...r })) }
    },
    async rate(id, good, topic) { delete me.ratings[id]; if (good !== null) me.ratings[id] = { good, topic }; if (good === false) me.started = me.started.filter(v => v !== id); return keep() },
    async started(id, on) { me.started = [...(on ? [id] : []), ...me.started.filter(v => v !== id)]; return keep() },
    async shown(ids) { for (const id of ids) me.shown[id] = [...new Set([...me.shown[id] ?? [], today()])].slice(-30); return keep() },
    async save(id, on) { me.saved = [...(on ? [id] : []), ...me.saved.filter(v => v !== id)]; return keep() },
    async watched(id, on) { if (on) me.started = me.started.filter(v => v !== id); me.watched = [...me.watched.filter(v => v !== id), ...(on ? [id] : [])]; return keep() },
    async tonight(night, picks) { me.nights = [{ night, picks }, ...me.nights.filter(n => n.night !== night)].slice(0, 30); return keep() },
    async channel(id, rule) { if (rule) me.channels[id] = { rule, name: library.channels.find(c => c.id === id)?.name ?? [...videos.values()].find(v => v.channel_id === id)?.channel }; else delete me.channels[id]; return keep() },
    async settings(changes) { Object.assign(me.settings, changes); keep(); return { settings: me.settings } },
    async addTopic(name) {
      if (allTopics().some(t => t.name.toLowerCase() === name.toLowerCase())) refuse(409, 'You already have that topic.')
      const words = fold(name).split(/[\s/&,]+/).filter(w => w && !STOP.has(w))
      const topic = { id: 'custom-' + Date.now(), name, group: 'Your topics', custom: true, terms: [fold(name), words.map(w => forms(w).join('|')).join(' + ')] }
      if (words.length === 1) topic.terms = forms(words[0])
      topic.count = (await rank([topic], { n: 500 })).feeds[topic.id].length
      me.custom.push(topic)
      keep()
      return { topic: { ...topic, at: library.at ?? null } }
    },
    async deleteTopic(id) { me.custom = me.custom.filter(t => t.id !== id); delete me.paths[id]; me.settings.picks = me.settings.picks.filter(p => p !== id); return keep() },
    async collect() { refuse(409, 'This demo uses saved videos, so it can’t collect new ones.') },
    async exportLink() { return URL.createObjectURL(new Blob([JSON.stringify({ app: 'Deepcut', version: 2, ...me }, null, 1)], { type: 'application/json' })) },
    async startTest(id) {
      const topic = allTopics().find(t => t.id === id), open = me.tests.find(t => t.topic === id && !t.answers && t.videos.every(v => videos.has(v)))
      if (!topic) refuse(404, 'That topic doesn’t exist.')
      if (open) return publicTest(open)
      const skip = new Set([...Object.keys(me.ratings), ...me.watched, ...me.started, ...me.tests.flatMap(t => t.videos)])
      const { feeds } = await rank([topic], { n: SIDE, isCandidate: (v, h) => h.ranks.length && !skip.has(v) })
      const searches = library.searches.filter(s => s.topic === id).map(s => s.ids.filter(v => videos.has(v) && !skip.has(v))), youtube = []
      while (youtube.length < SIDE && searches.some(s => s.length)) for (const s of searches) {
        while (youtube.includes(s[0])) s.shift()
        if (s.length && youtube.length < SIDE) youtube.push(s.shift())
      }
      const sides = { deepcut: feeds[id].map(v => v.id), youtube }
      if (sides.deepcut.length < SIDE || youtube.length < SIDE) refuse(409, 'There are not enough new videos for a fair test of this topic. Try another topic.')
      const mixed = [...new Set([...sides.deepcut, ...youtube])].map(v => [Math.random(), v]).sort((a, b) => a[0] - b[0]).map(([, v]) => v)
      const test = { id: 't' + Date.now(), topic: id, name: topic.name, at: Math.floor(Date.now() / 1000), sides, videos: mixed, answers: null }
      me.tests.push(test)
      keep()
      return publicTest(test)
    },
    async finishTest(id, answers) {
      const test = me.tests.find(t => t.id === id && !t.answers) ?? refuse(404, 'That taste test doesn’t exist.')
      test.answers = answers
      keep()
      return { result: result(test), overall: overall(finished()) }
    },
    async tests() { const all = finished(); return { overall: overall(all), sessions: all.reverse() } },
  }
})()
