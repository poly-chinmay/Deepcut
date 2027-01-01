const SERVER = 'http://127.0.0.1:8787'
const $ = id => document.getElementById(id)
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch { return d } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)) },
}
let feed = {}, live = false, note = '', last = null
let picked = store.get('topics', null)          // topic names the person chose
let ratings = store.get('ratings', {})          // video id -> true (good) or false (hidden)

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props)
  e.append(...kids)
  return e
}
const count = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? Math.round(n / 1e3) + 'K' : String(n)
function clock(s) {
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = n => String(n).padStart(2, '0')
  return (h ? h + ':' + two(m) : m) + ':' + two(s % 60)
}

async function call(path, body) {
  const r = await fetch(SERVER + path, body && { method: 'POST', headers: { 'X-Feed': '1' }, body: JSON.stringify(body) })
  const data = await r.json()
  if (!r.ok) throw Object.assign(new Error(data.error), { answered: true })
  return data
}

/** One video from each picked topic in turn, skipping hidden ones. */
function videos() {
  const lists = picked.filter(t => feed[t]).map(t => feed[t].videos.map(v => ({ ...v, topic: t })))
  const out = [], seen = new Set()
  for (let i = 0; lists.some(l => i < l.length); i++)
    for (const l of lists) {
      const v = l[i]
      if (v && !seen.has(v.id) && ratings[v.id] !== false) { seen.add(v.id); out.push(v) }
    }
  return out.slice(0, 24)
}

function rate(v, good) {
  last = good === false ? { v, was: ratings[v.id] } : null
  if (good === undefined) delete ratings[v.id]
  else ratings[v.id] = good
  store.set('ratings', ratings)
  if (live) call('/rate', { id: v.id, topic: v.topic, title: v.title, good: good ?? null }).catch(() => {})
  draw()
}

function card(v) {
  const href = 'https://www.youtube.com/watch?v=' + encodeURIComponent(v.id)
  const img = el('img', { src: `https://i.ytimg.com/vi/${encodeURIComponent(v.id)}/mqdefault.jpg`, alt: '', loading: 'lazy' })
  img.addEventListener('error', () => img.remove())
  const good = el('button', { textContent: 'Good' })
  good.setAttribute('aria-pressed', ratings[v.id] === true)
  good.addEventListener('click', () => rate(v, ratings[v.id] === true ? undefined : true))
  const hide = el('button', { textContent: 'Not for me' })
  hide.addEventListener('click', () => rate(v, false))
  return el('article', {},
    el('a', { href }, el('div', { className: 'thumb' }, img, el('span', { textContent: clock(v.secs) })), el('h2', { textContent: v.title })),
    el('p', { textContent: `${v.channel}, ${count(v.views)} views, ${v.published}` }),
    el('p', { className: 'why', textContent: v.why }),
    el('div', { className: 'rate' }, good, hide))
}

function draw() {
  $('topics').replaceChildren(...Object.keys(feed).map(t => {
    const b = el('button', { textContent: t })
    b.setAttribute('aria-pressed', picked.includes(t))
    b.addEventListener('click', () => {
      picked = picked.includes(t) ? picked.filter(x => x !== t) : [...picked, t]
      store.set('topics', picked); note = ''; last = null
      draw()
    })
    return b
  }))
  const list = videos(), times = picked.filter(t => feed[t]).map(t => feed[t].at)
  $('grid').replaceChildren(...(list.length ? list.map(card) : [el('p', { textContent: picked.length ? 'Nothing left here. Get new videos or pick another topic.' : 'Pick a topic to fill your feed.' })]))
  const when = times.length ? 'Videos from ' + new Date(Math.min(...times) * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) + '.' : ''
  $('status').textContent = note || (live ? when : when + ' The feed server is off, so this is your last saved feed.')
  $('undo').hidden = !last
  $('refresh').disabled = !live || !picked.length
}

$('undo').addEventListener('click', () => { const { v, was } = last; rate(v, was) })
$('refresh').addEventListener('click', async () => {
  const before = JSON.stringify(feed)
  note = 'Getting new videos. This takes a few seconds.'; draw(); $('refresh').disabled = true
  try {
    feed = await call('/refresh', { topics: picked }); store.set('feed', feed)
    note = JSON.stringify(feed) === before ? 'These topics were updated in the last 10 minutes.' : ''
  } catch (e) {
    if (e.answered) note = e.message + '.'
    else { live = false; note = '' }
  }
  draw()
})

async function start() {
  try { feed = await call('/feed'); live = true } catch {}
  if (live && Object.keys(feed).length) store.set('feed', feed)
  else feed = store.get('feed', null) ?? await (await fetch('saved-feed.json')).json()
  picked ??= Object.keys(feed).slice(0, 2)
  draw()
}
start()
