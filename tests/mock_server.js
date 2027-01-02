// The API of docs/architecture.md with made-up videos, for working on the app: node tests/mock_server.js, then open the address.
// The tests use makeMock() and change `mock` while it runs.
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')

const APP = path.join(__dirname, '..', 'app'), HOSTED = path.join(__dirname, '..', 'hosted')
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.wasm': 'application/wasm' }
const now = () => Math.floor(Date.now() / 1000)
const DEFAULTS = { match: .35, found: .25, niche: .25, lasting: .15, depth: .2, hype: -.3, niche_views: 8000, min_secs: 480, max_views: 100000 }

const EVIL = '<img src=x onerror="window.hacked=1"> & <b>bold</b>'
const TOPICS = [['ai-agents', 'AI agents', 'AI engineering'], ['llm-evals', 'LLM evals', 'AI engineering'], ['type-design', 'Type design', 'Design'],
  ['motion', 'Motion design', 'Design'], ['compilers', 'Compilers', 'Programming'], ['databases', 'Database internals', 'Programming']]

/** 40 videos per topic, of 12, 35 and 80 minutes, from 8 channels. Number 7 is the same video in every topic. */
const makeVideo = (topic, name, n) => ({
  id: n === 7 ? 'shared' : `${topic}-${n}`, title: topic === 'ai-agents' && n === 0 ? EVIL : `${name} talk number ${n}`,
  channel: `Channel ${n % 8}`, channel_id: `UC${n % 8}`, views: n === 1 ? 1 : 1200 * (n + 1), secs: [720, 2100, 4800][n % 3],
  published_at: now() - (n ? n * 31 : 740) * 86400, snippet: null })

function makeMock() {
  const mock = {
    topics: TOPICS.map(([id, name, group]) => ({ id, name, group, custom: false, at: now() - 7200 })),
    videos: Object.fromEntries(TOPICS.map(([id, name]) => [id, [...Array(40).keys()].map(n => makeVideo(id, name, n))])),
    settings: { picks: [], length: 'any', tuning: {}, onboarded: false },
    ratings: {}, saved: [], started: [], watched: [], shown: {}, channels: {}, nights: [], paths: {}, tests: [],
    collector: { state: 'idle', message: 'The next look for new videos is tonight.', resting_until: null, searches_left: 9, pages_left: 55, queued: 0, done: 4, last_at: now() - 7200 },
    calls: [],             // every change the app asked for, like "rate ai-agents-1 true"
    headers: {},           // sent with the app's files
    refused: [],           // requests that the real server would refuse
    feeds: 0, slow: 0, broken: '',   // how often the feed was read, ms before each answer, and a path that fails
    accounts: null,        // the hosted version when this is {code, people: {email: terms agreed?}, email: who is signed in or null, sessions: []}
    busy: [],              // one [status, seconds] for each of the next requests: too much to do, as a hosted server says it
    addVideo(topic, rest) {
      mock.videos[topic].unshift({ ...makeVideo(topic, topic, 1), ...rest })
      mock.topics.find(t => t.id === topic).at = now() + mock.videos[topic].length
    },
  }
  mock.topics.unshift({ id: 'comedy', name: 'Comedy', group: 'Sections', section: true, about: 'Stand-up and sketches.', custom: false, at: now() - 7200 })
  mock.videos.comedy = [...Array(40).keys()].map(n => makeVideo('comedy', 'Comedy', n))
  mock.topics.push({ id: 'jazz', name: 'Jazz', group: 'Music', custom: false, at: null })
  mock.videos.jazz = []
  const all = () => mock.topics.flatMap(t => mock.videos[t.id].map(v => ({ ...v, topic: t.id })))
  const byId = id => all().find(v => v.id === id)

  /** Not the real ranking, but it reacts to ratings, follows, tuning and hidden things in the same direction. */
  function rank(topic) {
    const tuning = { ...DEFAULTS, ...mock.settings.tuning }
    return mock.videos[topic].map((v, i) => {
      const parts = { match: 1, found: 1 - i / 40, niche: Math.exp(-((Math.log10(v.views) - Math.log10(tuning.niche_views)) ** 2)), lasting: .5, depth: Math.min(1, Math.max(0, v.secs - 480) / 2220), hype: 0 }
      const taste = (mock.ratings[v.id]?.good ? .1 : 0) + (mock.channels[v.channel_id]?.rule === 'follow' ? .1 : 0)
      return { ...v, parts, taste, score: Object.entries(parts).reduce((sum, [k, x]) => sum + tuning[k] * x, taste), ...(i % 3 === 2 && topic !== 'comedy' && { inside: { substance: .8, moment: { at: 760, title: `Worked example ${i}` } } }), why: ['topic is in the title', 'under 25,000 views', i % 2 ? 'a year or more old' : 'found in 2 searches'] }
    }).filter(v => v.secs >= tuning.min_secs && mock.ratings[v.id]?.good !== false && !mock.watched.includes(v.id) && !mock.started.includes(v.id) && mock.channels[v.channel_id]?.rule !== 'block')
      .sort((a, b) => b.score - a.score).slice(0, 60)
  }

  const count = id => mock.videos[id].length
  const on = (name, { id, on }) => { mock[name] = mock[name].filter(v => v !== id); if (on) mock[name][name !== 'watched' ? 'unshift' : 'push'](id) }
  const result = t => ({ id: t.id, topic: t.topic, name: mock.topics.find(x => x.id === t.topic).name, at: t.at,
    ...Object.fromEntries(['deepcut', 'youtube'].map(s => [s, { would_watch: t.sides[s].filter(v => t.answers[v]).length, of: 5 }])),
    videos: t.videos.map(v => ({ id: v.id, title: v.title, channel: v.channel, answer: t.answers[v.id], sources: Object.keys(t.sides).filter(s => t.sides[s].includes(v.id)) })) })
  function overall() {
    const done = mock.tests.filter(t => t.answers).map(result), rate = s => done.reduce((sum, r) => sum + r[s].would_watch, 0) / (5 * done.length)
    if (!done.length) return { sessions: 0, needed: 8, message: 'You have not finished a taste test yet.' }
    return { sessions: done.length, needed: 8, deepcut: rate('deepcut'), youtube: rate('youtube'), difference: rate('deepcut') - rate('youtube'), interval: done.length < 8 ? null : [-.04, .31], winner: null,
      message: done.length < 8 ? `It is too early to tell. You have finished ${done.length} of the 8 tests it takes to say anything.` : 'No clear difference so far. What you see could be chance.' }
  }

  const routes = {
    'GET state': () => ({ version: 2, ...(mock.accounts && { account: { email: mock.accounts.email } }), engine: 'Blood', settings: mock.settings, collector: mock.collector, counts: { videos: all().length, channels: 8 },
      topics: mock.topics.map(t => ({ ...t, count: count(t.id) })),
      actions: { ratings: Object.fromEntries(Object.entries(mock.ratings).map(([id, r]) => [id, r.good])), saved: mock.saved.map(byId).filter(Boolean), started: mock.started.map(byId).filter(Boolean), watched: mock.watched, channels: mock.channels,
        nights: mock.nights.map(n => ({ ...n, picks: n.picks.map(p => ({ ...byId(p.id), ...p })) })),
        paths: Object.fromEntries(Object.entries(mock.paths).map(([t, p]) => [t, { ...p, at: 1, steps: p.steps.map(s => ({ ...s, videos: s.videos.map(id => ({ ...byId(id), topic: t })) })) }])) } }),
    'GET feed': (_, query) => { mock.feeds++; return { at: now(), feeds: Object.fromEntries((query.get('topics') || '').split(',').filter(id => mock.videos[id]).map(id => [id, rank(id)])) } },
    'GET path': (_, query) => ({ videos: mock.videos[query.get('topic')].filter(v => v.secs >= 480).map((v, i) => ({ ...v, topic: query.get('topic'), score: 1 - i / 100, parts: { depth: .5 } })) }),
    'POST path': b => { mock.calls.push(`path ${b.topic} ${b.path ? 'on' : 'off'}`); if (b.path) mock.paths[b.topic] = b.path; else delete mock.paths[b.topic]; return { ok: true } },
    'GET find': (_, query) => ({ videos: [...new Map(all().filter(v => v.title.toLowerCase().includes(query.get('q').toLowerCase())).map(v => [v.id, v])).values()].slice(0, 40),
      moments: query.get('q').toLowerCase() === 'worked' ? [{ video: all().find(v => v.topic === 'databases'), at: 3725, title: EVIL }] : [] }),
    'GET ask': (_, query) => {
      const [topics, words] = ['topics', 'words'].map(key => (query.get(key) || '').split(',').filter(Boolean)), fits = v => v.secs >= (query.get('min') ?? 0) && v.secs <= (query.get('max') ?? 1e9)
      return { feeds: Object.fromEntries(topics.filter(id => mock.videos[id]).map(id => [id, rank(id).filter(fits)])), found: mock.topics.flatMap(t => rank(t.id).map(v => ({ ...v, topic: t.id }))).filter(v => fits(v) && words.some(w => v.title.toLowerCase().includes(w))),
        counts: Object.fromEntries(words.map(w => [w, all().filter(v => v.title.toLowerCase().includes(w)).length])) }
    },
    'GET taste': () => {
      const ratings = Object.entries(mock.ratings).map(([id, r]) => ({ ...byId(id), ...r })).reverse(), good = ratings.filter(r => r.good).length
      return { defaults: DEFAULTS, tuning: mock.settings.tuning, ratings,
        taste: ratings.length ? { channels: [{ name: 'Channel 3', effect: .6, good: 3, bad: 0 }, { name: 'Channel 5', effect: -.4, good: 1, bad: 3 }], words: [{ name: 'talk', effect: .3, good, bad: 1 }], lengths: [{ name: 'long', effect: .7, good: 5, bad: 0 }, { name: 'short', effect: -.5, good: 0, bad: 4 }] } : { channels: [], words: [], lengths: [] } }
    },
    'GET export': () => ({ app: 'Deepcut' }),
    'GET tastetest': () => ({ overall: overall(), sessions: mock.tests.filter(t => t.answers).map(result).reverse() }),
    'POST rate': b => { if (b.topic && !mock.topics.some(t => t.id === b.topic)) return [400, { error: 'That topic doesn\'t exist.' }]; mock.calls.push(`rate ${b.id} ${b.good}`); if (b.good === null) delete mock.ratings[b.id]; else mock.ratings[b.id] = { good: b.good, topic: b.topic }; return { ok: true } },
    'POST save': b => { mock.calls.push(`save ${b.id} ${b.on}`); on('saved', b); return { ok: true } },
    'POST started': b => { mock.calls.push(`started ${b.id} ${b.on}`); on('started', b); return { ok: true } },
    'POST shown': b => { for (const id of b.ids) mock.shown[id] = b.at; return { ok: true } },
    'POST tonight': b => { mock.calls.push(`tonight ${b.night} ${b.picks.map(p => p.id).join()}`); if (mock.nights.find(n => n.night === b.night)?.picks[0].id !== b.picks[0].id && mock.nights.some(n => n.night === b.night)) return { ok: true }; mock.nights = [b, ...mock.nights.filter(n => n.night !== b.night)]; return { ok: true } },
    'POST watched': b => { if (b.on) on('started', { id: b.id, on: false }); mock.calls.push(`watched ${b.id} ${b.on}`); on('watched', b); return { ok: true } },
    'POST channel': b => { mock.calls.push(`channel ${b.id} ${b.rule}`); if (b.rule) mock.channels[b.id] = { rule: b.rule, name: all().find(v => v.channel_id === b.id).channel }; else delete mock.channels[b.id]; return { ok: true } },
    'POST settings': b => { mock.calls.push('settings ' + Object.keys(b).join()); Object.assign(mock.settings, b); return { settings: mock.settings } },
    'POST topics': b => {
      mock.calls.push('topic ' + b.name)
      if (mock.topics.some(t => t.name.toLowerCase() === b.name.toLowerCase())) return [409, { error: 'You already have that topic.' }]
      const topic = { id: 'custom-' + b.name.toLowerCase().replaceAll(' ', '-'), name: b.name, group: 'Your topics', custom: true, at: null }
      mock.topics.push(topic)
      mock.videos[topic.id] = []
      return [201, { topic }]
    },
    'POST collect': b => { mock.calls.push('collect ' + b.topics.join()); Object.assign(mock.collector, { state: 'working', message: 'Reading the newest videos of Channel 3.', queued: 2 }); return { collector: mock.collector } },
    'POST tastetest': b => {
      const open = mock.tests.find(t => t.topic === b.topic && !t.answers)
      const pool = mock.videos[b.topic].slice(8, 17).sort((a, c) => a.id.localeCompare(c.id)).map(({ id, title, channel, channel_id, published_at, snippet }) => ({ id, title, channel, channel_id, published_at, snippet }))
      const ids = pool.map(v => v.id), test = open ?? { id: 't' + mock.tests.length, topic: b.topic, at: now(), videos: pool, sides: { deepcut: ids.slice(0, 5), youtube: ids.slice(4) }, answers: null }
      if (!open) mock.tests.push(test)
      return [201, { id: test.id, topic: test.topic, videos: test.videos }]
    },
  }

  /** What hosted/identity.py answers, for one browser. Gives [status, answer], or nothing when the request can go on. */
  function account(method, name, id, body) {
    const a = mock.accounts
    if (!a) return
    if (`${method} ${name} ${id}` === 'POST account code') return [202, { ok: true }]
    if (`${method} ${name} ${id}` === 'POST account session') {
      if (body.code !== a.code) return [400, { error: 'That is not the code, or it is too old. Ask for a new one.' }]
      if (!a.people[body.email] && !body.agreed) return [409, { error: 'Agree to the terms first.', needs: 'terms', version: '2027-01-03' }]
      a.people[body.email] = true
      a.email = body.email
      a.sessions = [{ id: 's1', started_at: now(), seen_at: now(), device: 'Safari on iPhone', current: true }, { id: 's2', started_at: now() - 86400, seen_at: now() - 3600, device: 'Firefox on Windows', current: false }]
      return [201, { account: { email: a.email } }]
    }
    if (!a.email) return [401, { error: 'Sign in first.' }]
    if (name !== 'account') return
    if (method === 'GET') return [200, { email: a.email, created_at: now() - 86400, agreed: { terms: '2027-01-03', at: now() }, sessions: a.sessions }]
    if (id === 'sessions') a.sessions = a.sessions.filter(s => s.current)
    else { if (!id) delete a.people[a.email]; a.email = null }
    return [200, { ok: true }]
  }

  function answer(req, res, text) {
    const url = new URL(req.url, 'http://x'), send = (code, value) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)) }
    if (!url.pathname.startsWith('/api/')) {
      // As hosted/app.py does it: the pages that anyone may read are not in the app's folder.
      const asked = { '/': '/index.html', '/about.html': '/about/index.html' }[url.pathname] ?? path.normalize(url.pathname)
      const root = asked.startsWith('/legal/') || asked.startsWith('/about/') ? HOSTED : APP
      const file = path.join(root, root === HOSTED ? asked.replace('/legal/', '/pages/') : asked)
      if (!file.startsWith(root) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, { error: 'There is nothing at this address.' })
      res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] ?? 'application/octet-stream', ...mock.headers })
      return res.end(fs.readFileSync(file))
    }
    const { origin, host } = req.headers
    if ((origin && !origin.startsWith('chrome-extension://') && origin !== 'http://' + host) || (req.method !== 'GET' && req.headers['x-feed'] !== '1')) {
      mock.refused.push(`${req.method} ${req.url}`)
      return send(403, { error: 'Only Deepcut can use this server.' })
    }
    const [, , name, id] = url.pathname.split('/'), body = text ? JSON.parse(text) : {}
    if (mock.busy.length) { const [status, wait] = mock.busy.shift(); res.setHeader('Retry-After', wait); return send(status, { error: 'That was a lot at once.' }) }
    if (mock.broken === name) return send(500, { error: 'Something went wrong in the server. Details are in its window.' })
    if (req.method === 'DELETE' && name === 'topics') {
      mock.topics = mock.topics.filter(t => t.id !== id)
      delete mock.videos[id]
      mock.settings.picks = mock.settings.picks.filter(p => p !== id)
      return send(200, { ok: true })
    }
    if (name === 'tastetest' && id) {
      const test = mock.tests.find(t => t.id === id)
      test.answers = body.answers
      return send(200, { result: result(test), overall: overall() })
    }
    const ofAccount = account(req.method, name, id, body)
    if (ofAccount) return send(...ofAccount)
    const said = routes[`${req.method} ${name}`]?.(body, url.searchParams) ?? [404, { error: 'There is nothing at this address.' }]
    Array.isArray(said) ? send(...said) : send(200, said)
  }

  let server
  mock.start = port => new Promise((resolve, reject) => {
    server = http.createServer((req, res) => {
      let text = ''
      req.on('data', part => { text += part })
      req.on('end', () => setTimeout(() => answer(req, res, text), mock.slow))
    })
    server.once('error', reject).listen(port, '127.0.0.1', () => resolve(server.address().port))
  })
  mock.stop = () => new Promise(resolve => { server.close(resolve); server.closeAllConnections() })
  return mock
}

module.exports = { makeMock, makeVideo, EVIL }

if (require.main === module) makeMock().start(Number(process.env.PORT || 8787)).then(port => console.log(`The mock server is on http://127.0.0.1:${port}`))
