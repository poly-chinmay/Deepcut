// The early access page: four questions, and each answer presses something into one record. Only while a code is on its way are the answers kept, in this tab.
'use strict'
const $ = id => document.getElementById(id), all = (q, from = document) => [...from.querySelectorAll(q)]
const calm = matchMedia('(prefers-reduced-motion: reduce)'), STEPS = ['open', 'topics', 'length', 'find', 'email', 'code', 'done']
const INKS = [['#f2542d', '#150805', '#ffd3bf'], ['#2743dc', '#fff', '#ff9fbd'], ['#f4a9c8', '#2c0d20', '#cf2350'], ['#f6bf26', '#211703', '#dd4f1b'], ['#0a675c', '#fff', '#a5e8cf'], ['#76296b', '#fff', '#ff9469'], ['#97cff0', '#0b1d2a', '#2350bd']]
const MINUTES = [10, 15, 20, 30, 45, 60, 90, 120, 180]
const QUIPS = ['One coffee.', 'A short walk.', 'Lunch.', 'The whole train ride.', 'A proper lecture.', 'Phone in the other room.', 'Instead of a film.', 'The evening is gone, and you are fine with it.', 'See you tomorrow.']
const isPreview = document.documentElement.hasAttribute('data-preview')
const answers = { topics: [], minutes: 4, find: '', email: '' }      // topics: [{id, name, ink}], in the order of their tracks
let step = 'open'
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), mix = (a, b, t) => a + (b - a) * t
const sectionOf = name => document.querySelector(`section[data-step=${name}]`)

// Sound. Off until someone asks for it. Each step adds an instrument, at the film's 125 beats a minute.

const sound = (() => {
  const BEAT = 60 / 125, CHORDS = [[57, 60, 64, 67], [53, 57, 60, 64], [48, 55, 60, 64], [55, 59, 62, 65]], hz = n => 440 * 2 ** ((n - 69) / 12)
  let ctx, out, hiss, scratch, timer, next = 0, tick = 0, began = 0
  function start() {
    ctx = new (window.AudioContext || window.webkitAudioContext)()
    const press = ctx.createDynamicsCompressor()
    out = ctx.createGain(); out.gain.value = .5; out.connect(press).connect(ctx.destination)
    hiss = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate)
    const d = hiss.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1
    const n = ctx.createBufferSource(), band = ctx.createBiquadFilter(); n.buffer = hiss; n.loop = true; band.type = 'bandpass'; band.Q.value = 2.5
    const g = ctx.createGain(); g.gain.value = 0; n.connect(band).connect(g).connect(out); n.start(); scratch = { g, band }
  }
  function note(at, n, long, loud, type = 'triangle', bright = 2400, to) {
    const o = ctx.createOscillator(), g = ctx.createGain(), f = ctx.createBiquadFilter()
    o.type = type; o.frequency.setValueAtTime(hz(n), at); if (to) o.frequency.exponentialRampToValueAtTime(to, at + long)
    f.frequency.setValueAtTime(bright, at); f.frequency.exponentialRampToValueAtTime(Math.max(200, bright / 5), at + long)
    g.gain.setValueAtTime(.0001, at); g.gain.exponentialRampToValueAtTime(loud, at + .006); g.gain.exponentialRampToValueAtTime(.0001, at + long)
    o.connect(f).connect(g).connect(out); o.start(at); o.stop(at + long + .02)
  }
  function hat(at, loud, long = .05) {
    const n = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain(); n.buffer = hiss; f.type = 'highpass'; f.frequency.value = 7500
    g.gain.setValueAtTime(loud, at); g.gain.exponentialRampToValueAtTime(.0001, at + long); n.connect(f).connect(g).connect(out); n.start(at, Math.random() * .5, long + .02)
  }
  function plan() {
    while (next < ctx.currentTime + .15) {
      const s = tick % 16, chord = CHORDS[Math.floor(tick / 32) % 4], level = STEPS.indexOf(step), at = next + (s % 2 ? .02 : 0)
      if (s % 4 === 0) note(at, 52, .22, .9, 'sine', 900, 42)
      if (s % 4 === 2) hat(at, .16); else if (s % 2) hat(at, .05)
      if (level >= 1 && (s === 4 || s === 12)) { hat(at, .28, .16); note(at, 62, .09, .18, 'triangle', 1800) }
      if (level >= 2 && [0, 3, 6, 10, 11, 14].includes(s)) note(at, chord[0] - 24 + (s === 14 ? 12 : 0), .2, .42, 'sawtooth', 620)
      if (level >= 3 && [2, 5, 10, 13].includes(s)) chord.forEach(n => note(at, n + 12, .16, .07, 'sawtooth', 2600))
      if (level >= 4) note(at, chord[(tick * 3) % 4] + 24, .18, .06, 'square', 3200)
      next += BEAT / 4; tick++
    }
  }
  const isOn = () => Boolean(timer)
  return {
    isOn,
    toggle() {
      if (timer) { clearInterval(timer); timer = null; ctx.suspend(); return }
      if (!ctx) start()
      ctx.resume(); began = next = ctx.currentTime + .06; tick = 0; timer = setInterval(plan, 40)
    },
    pause(off) { if (timer) { if (off) ctx.suspend(); else ctx.resume() } },
    beat: () => timer ? clamp(1 - Math.max(0, ctx.currentTime - began) / BEAT % 1 * 2.4) : 0,
    pluck(i) { if (timer) [0, 7].forEach((n, j) => note(ctx.currentTime + j * .05, 69 + [0, 3, 5, 7, 10][i % 5] + n + 12 * (Math.floor(i / 5) % 2), .5, .28, 'triangle', 5000)) },
    thump() { if (timer) { note(ctx.currentTime, 45, .5, 1, 'sine', 700, 30); hat(ctx.currentTime, .4, .5) } },
    rub(speed) { if (timer) { scratch.g.gain.setTargetAtTime(clamp(Math.abs(speed) / 1600) * .7, ctx.currentTime, .015); scratch.band.frequency.setTargetAtTime(300 + Math.abs(speed) * 2, ctx.currentTime, .015) } },
  }
})()

// The record

const spring = (x, k = 110, c = 15) => ({ x, v: 0, to: x, k, c, step(dt) { this.v += ((this.to - this.x) * this.k - this.v * this.c) * dt; this.x += this.v * dt; return Math.abs(this.v) + Math.abs(this.to - this.x) > .0005 }, set(x) { this.x = this.to = x; this.v = 0 } })
const at = { x: spring(0), y: spring(0), d: spring(600) }, arm = spring(48, 40, 11), out = spring(0, 70, 13)
const record = $('record'), pen = $('grooves').getContext('2d'), print = record.querySelector('.print'), words = record.querySelector('.words')
const turn = { angle: 0, speed: 200, held: null }
let tracks = []                     // {ink, w: spring}, the outermost first
let isStale = true
const R = 700, WAX = .5, EDGE = .97

// Light and dark lines over whatever colour is below, so black vinyl and coloured vinyl look pressed alike.
const lines = (() => {
  const c = document.createElement('canvas'); c.width = c.height = R * 2
  const x = c.getContext('2d'); let s = 7
  const some = () => (s = s * 16807 % 2147483647) / 2147483647
  x.lineWidth = 1.4
  for (let r = R * EDGE; r > R * WAX; r -= 3.4) { const isDark = some() < .5; x.strokeStyle = isDark ? `rgba(0,0,0,${.08 + some() * .2})` : `rgba(255,255,255,${.04 + some() * .14})`; x.beginPath(); x.arc(R, R, r, 0, 7); x.stroke() }
  for (const r of [.37, .485]) { x.strokeStyle = 'rgba(255,255,255,.16)'; x.beginPath(); x.arc(R, R, R * r, 0, 7); x.stroke() }
  x.strokeStyle = 'rgba(255,255,255,.3)'; x.lineWidth = 4; x.beginPath(); x.arc(R, R, R - 3, 0, 7); x.stroke()
  return c
})()

function drawRecord(pen, size) {
  pen.save(); pen.scale(size / (R * 2), size / (R * 2)); pen.clearRect(0, 0, R * 2, R * 2)
  const disc = (r, fill) => { pen.fillStyle = fill; pen.beginPath(); pen.arc(R, R, R * Math.max(0, r), 0, 7); pen.fill() }
  disc(1, '#17131a')
  const whole = Math.max(3, tracks.reduce((n, t) => n + Math.max(0, t.w.x), 0))
  let r = EDGE
  for (const t of tracks) {
    const wide = Math.max(0, t.w.x) / whole * (EDGE - WAX)
    disc(r, INKS[t.ink][0]); r -= wide; disc(r, '#17131a')
    if (wide > .03 && r > WAX + .01) { pen.strokeStyle = '#0c0a0d'; pen.lineWidth = 7; pen.beginPath(); pen.arc(R, R, R * r, 0, 7); pen.stroke() }
  }
  pen.drawImage(lines, 0, 0)
  pen.restore()
}

// Where the record is on each screen

let W = innerWidth, H = innerHeight
let act = null                      // between the steps, where the record is instead
const isWide = () => W >= 860
function place(isNow) {
  W = innerWidth; H = Math.round(visualViewport ? visualViewport.height * (visualViewport.scale || 1) : innerHeight)
  document.body.style.setProperty('--h', H + 'px')
  const wide = isWide(), rest = wide ? Math.min(H * .86, W * .45) : 0
  let to
  if (step === 'open') to = wide ? { d: Math.min(W * .85, H * 1.3), x: W * .78, y: H * 1.18 } : { d: W * 1.4, x: W * .8, y: H * 1.06 }
  else if (step === 'done' || step === 'code') {
    const s = wide ? Math.min(H * .6, W * .3) : Math.min(W * .56, H * .36), left = wide ? W * .93 - s * 1.46 : (W - s * 1.42) / 2, top = wide ? (H - s) / 2 : 66
    Object.assign(sleeve, { s, left, top }); to = { d: s * .95, x: left + s * .5, y: top + s * .5 }
    document.body.style.setProperty('--top', s + 40 + 'px')
  } else if (wide) to = { d: rest * (step === 'length' ? mix(.72, 1.04, answers.minutes / 8) : 1), x: W - rest * .6, y: H * .53 }
  else {
    const isShort = H < 560, room = H * (isShort ? .2 : step === 'topics' || step === 'email' ? .25 : .33), d = Math.min(W * .9, room * (isShort ? 1.8 : 1.22)) * (step === 'length' ? mix(.84, 1.02, answers.minutes / 8) : 1)
    to = { d, x: W / 2, y: 50 + room - d / 2 }
    document.body.style.setProperty('--top', room + 16 + 'px')
  }
  if (act) to = act()
  for (const k in to) isNow || calm.matches ? at[k].set(to[k]) : at[k].to = to[k]
  const sky = $('sky'), dots = Math.min(2, devicePixelRatio || 1); sky.width = W * dots; sky.height = innerHeight * dots; air.scale(dots, dots)
}
const ARM = { open: 64, topics: 42, length: 35, find: 29, email: 23, code: 64, done: 64 }, SPEED = { open: 200, topics: 46, length: 0, find: 16, email: 24, code: 30, done: 200 }

// Small records that fly: one from a topic to its track, and many at the end

const air = $('sky').getContext('2d'), flying = []
function drawFlying(dt) {
  air.clearRect(0, 0, W, innerHeight)
  for (let i = flying.length; i--;) {
    const f = flying[i]; f.t += dt
    if (f.to) {
      const t = clamp(f.t / .5), e = t * t * (3 - 2 * t)
      f.x = mix(f.from.x, at.x.x, e); f.y = mix(f.from.y, at.y.x, e) - Math.sin(t * Math.PI) * 120; f.r = mix(26, at.d.x * .1, e)
      if (t === 1) { flying.splice(i, 1); f.to(); continue }
    } else { f.v.y += 1500 * dt; f.x += f.v.x * dt; f.y += f.v.y * dt; if (f.y > innerHeight + 90) { flying.splice(i, 1); continue } }
    const [tone, , second] = INKS[f.ink], a = f.t * 9 + i
    air.fillStyle = f.isPlain ? '#17131a' : tone; air.beginPath(); air.arc(f.x, f.y, f.r, 0, 7); air.fill()
    air.strokeStyle = 'rgba(0,0,0,.22)'; air.lineWidth = 1.5; for (const k of [.86, .72, .58]) { air.beginPath(); air.arc(f.x, f.y, f.r * k, 0, 7); air.stroke() }
    air.fillStyle = f.isPlain ? tone : '#17131a'; air.beginPath(); air.arc(f.x, f.y, f.r * .4, 0, 7); air.fill()
    air.fillStyle = f.isPlain ? '#fff' : second; air.beginPath(); air.arc(f.x + Math.cos(a) * f.r * .22, f.y + Math.sin(a) * f.r * .22, f.r * .1, 0, 7); air.fill()
  }
}
function burst() {
  if (calm.matches) return
  const inks = answers.topics.length ? answers.topics.map(t => t.ink) : [0, 3]
  for (let i = 0; i < 44; i++) { const a = -Math.PI / 2 + (Math.random() - .5) * 2.4, v = 500 + Math.random() * 950; flying.push({ x: at.x.x, y: at.y.x, r: 12 + Math.random() * 30, ink: inks[i % inks.length], isPlain: i % 3 === 0, v: { x: Math.cos(a) * v, y: Math.sin(a) * v }, t: 0 }) }
}

// The sleeve, drawn from the answers, so nobody else gets the same

const sleeve = { s: 300, left: 0, top: 0 }
const SANS = 'Archivo, sans-serif', SERIF = 'Besley, Rockwell, serif'
function wrap(pen, text, width, most) {
  const rows = ['']
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const more = rows.at(-1) ? rows.at(-1) + ' ' + word : word
    if (pen.measureText(more).width <= width || !rows.at(-1)) rows[rows.length - 1] = more; else rows.push(word)
  }
  const fits = rows.length <= most && rows.every(r => pen.measureText(r).width <= width)
  return { fits, rows: rows.slice(0, most).map((r, i) => { let s = i === most - 1 && rows.length > most ? r + '…' : r; while (s.length > 2 && pen.measureText(s).width > width) s = s.replace(/.…?$/u, '') + '…'; return s }) }
}
function drawSleeve(pen, size) {
  const k = size / 1000, [tone, on, second] = INKS[answers.topics[0]?.ink ?? 0], other = answers.topics[1] ? INKS[answers.topics[1].ink][0] : second, title = answers.find.trim() || 'Deep cuts'
  pen.save(); pen.scale(k, k); pen.beginPath(); pen.rect(0, 0, 1000, 1000); pen.clip(); pen.fillStyle = tone; pen.fillRect(0, 0, 1000, 1000)
  let seed = 2166136261; for (const l of title + answers.minutes + answers.topics.map(t => t.id)) seed = Math.imul(seed ^ l.charCodeAt(0), 16777619)
  const next = n => { seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5; return (seed >>> 0) % n }
  const dot = (x, y, r, c) => { pen.fillStyle = c; pen.beginPath(); pen.arc(x, y, r, 0, 7); pen.fill() }, top = 520, either = () => next(3) ? on : other === tone ? second : other
  ;[() => { for (let i = 0; i < 21; i++) { const q = next(5); if (q > 3) continue; const a = 143, x = i % 7 * a, y = top + 52 + Math.floor(i / 7) * a; pen.fillStyle = either(); pen.beginPath(); const c = [[x, y, 0], [x + a, y, 1], [x + a, y + a, 2], [x, y + a, 3]][q]; pen.moveTo(c[0], c[1]); pen.arc(c[0], c[1], a, c[2] * Math.PI / 2, (c[2] + 1) * Math.PI / 2); pen.fill() } },
    () => { const p = next(13); for (let i = 0; i < 13; i++) { const t = 90 + next(380); pen.fillStyle = i === p ? second : on; pen.fillRect(i * 77 + 10, 1000 - t, 50, t) } },
    () => { const c = top + 130 + next(70), wave = (y, fill) => { pen.fillStyle = fill; pen.beginPath(); pen.moveTo(0, y); pen.bezierCurveTo(250, y - 230, 270, y + 170, 500, y); pen.bezierCurveTo(730, y - 170, 760, y + 230, 1000, y); pen.lineTo(1000, 1000); pen.lineTo(0, 1000); pen.fill() }; dot(160 + next(680), top + 40, 56, on); wave(c, on); wave(c + 150, second) },
    () => { const x = 300 + next(400); dot(x, 1000, 440, on); dot(x + 40, 1000, 300, second); dot(x + 70, 1000, 150, on) }][next(4)]()
  pen.fillStyle = on; pen.textBaseline = 'alphabetic'
  let f = 128, set; do { pen.font = `900 ${f}px ${SERIF}`; try { pen.letterSpacing = -f * .045 + 'px' } catch {} set = wrap(pen, title, 880, f > 80 ? 2 : 3); f -= 8 } while (!set.fits && f > 56); f += 8
  let y = 60 + f * .82; for (const r of set.rows) { pen.fillText(r, 58, y); y += f * .98 }
  try { pen.letterSpacing = '0px' } catch {}
  pen.font = `650 34px ${SANS}`; const names = answers.topics.map(t => t.name), list = names.length > 7 ? [...names.slice(0, 6), `${names.length - 6} more`] : names
  y += 4; for (const r of wrap(pen, [...list, MINUTES[answers.minutes] + ' minutes a side'].join(', '), 880, 3).rows) { pen.fillText(r, 60, y); y += 43 }
  pen.restore()
}

/** The picture to keep: the record half out of its sleeve, 1080 by 1350. */
function poster() {
  const c = document.createElement('canvas'), pen = c.getContext('2d'), disc = document.createElement('canvas'), ink = INKS[answers.topics[0]?.ink ?? 0]; c.width = 1080; c.height = 1350; disc.width = disc.height = 700
  const ground = ink[0] === '#f6bf26' ? INKS[0] : INKS[3]
  pen.fillStyle = ground[0]; pen.fillRect(0, 0, 1080, 1350); pen.fillStyle = ground[1]
  pen.font = `900 226px ${SERIF}`; try { pen.letterSpacing = '-12px' } catch {} pen.fillText('Deepcut', 46, 230); pen.font = `900 62px ${SERIF}`; try { pen.letterSpacing = '-2px' } catch {} pen.fillText('I’m on the list.', 60, 372)
  drawRecord(disc.getContext('2d'), 700); pen.drawImage(disc, 350, 455, 700, 700)
  const label = INKS[answers.topics[0]?.ink ?? 3]; pen.fillStyle = label[0]; pen.beginPath(); pen.arc(700, 805, 133, 0, 7); pen.fill(); pen.fillStyle = '#fff'; pen.beginPath(); pen.arc(700, 805, 9, 0, 7); pen.fill()
  pen.save(); pen.translate(60, 440); drawSleeve(pen, 730); pen.restore()
  pen.fillStyle = ground[1]; pen.font = `650 40px ${SANS}`; try { pen.letterSpacing = '0px' } catch {} pen.fillText('deepcut.page/early', 60, 1262)
  return c
}

// Every frame

let last = 0
function frame(now) {
  const dt = Math.min(.033, (now - last) / 1000 || .016); last = now
  for (const s of [at.x, at.y, at.d, arm, out]) calm.matches ? s.set(s.to) : s.step(dt)
  for (const t of tracks) if (calm.matches ? t.w.x !== t.w.to && (t.w.set(t.w.to), true) : t.w.step(dt)) isStale = true
  if (tracks.some(t => t.w.to === 0 && t.w.x < .01)) { tracks = tracks.filter(t => t.w.to || t.w.x >= .01); isStale = true }
  if (isStale) { drawRecord(pen, 1400); isStale = false }
  if (!turn.held) { turn.speed = mix(calm.matches ? 0 : SPEED[step], turn.speed, Math.exp(-dt * 2.6)); turn.angle += turn.speed * dt }
  sound.rub(turn.held || Math.abs(turn.speed) > 260 ? turn.speed : 0)
  const d = at.d.x * (1 + .014 * (calm.matches ? 0 : sound.beat())), x = at.x.x + out.x * sleeve.s * .44, y = at.y.x
  record.style.transform = `translate(${x}px,${y}px) scale(${Math.max(0, d / 1000)})`
  const upright = step === 'length' ? Math.sin(turn.angle / 40) * 7 : step === 'email' ? Math.sin(turn.angle / 30) * 9 : turn.angle
  words.style.transform = `rotate(${upright}deg)`; print.style.transform = `rotate(${step === 'email' ? upright : turn.angle}deg)`
  $('etching').style.transform = `rotate(${turn.angle}deg)`
  record.children[2].style.transform = `rotate(${Math.sin(turn.angle / 57) * 4}deg)`
  const p = { x: x + d * .6, y: y - d * .4 }
  $('arm').style.transform = `translate(${p.x}px,${p.y}px) scale(${d / 1000 * .97}) rotate(${146.3 - arm.x + Math.sin(turn.angle / 57) * .25}deg)`
  if (flying.length || frame.wasFlying) drawFlying(dt)
  frame.wasFlying = flying.length
  if (!document.hidden) requestAnimationFrame(frame)
}
addEventListener('visibilitychange', () => { sound.pause(document.hidden); if (!document.hidden) requestAnimationFrame(frame) })

// Taking hold of the record: a scratch anywhere, and the answer on "How long can you go?"

const angleAt = e => Math.atan2(e.clientY - at.y.x, e.clientX - at.x.x) * 180 / Math.PI
record.addEventListener('pointerdown', e => { record.setPointerCapture(e.pointerId); record.classList.add('held'); turn.held = { a: angleAt(e), t: e.timeStamp, sum: answers.minutes * 32 }; turn.speed = 0 })
record.addEventListener('pointermove', e => {
  if (!turn.held) return
  const a = angleAt(e), by = ((a - turn.held.a + 540) % 360) - 180, dt = Math.max(1, e.timeStamp - turn.held.t) / 1000
  turn.angle += by; turn.speed = mix(turn.speed, clamp(by / dt, -3000, 3000), .4); turn.held.a = a; turn.held.t = e.timeStamp
  if (step === 'length') { turn.held.sum = clamp(turn.held.sum + by, -16, 8 * 32 + 16); setMinutes(Math.round(turn.held.sum / 32)) }
})
for (const name of ['pointerup', 'pointercancel']) record.addEventListener(name, () => { turn.held = null; record.classList.remove('held') })

// The label in the middle

function label(big = '', small = '', ink = 3) {
  const [b, s] = words.children; b.textContent = big; s.textContent = small
  b.style.fontSize = Math.min(170, 300 / Math.max(1, big.length * .6)) + 'px'
  for (const [k, v] of [['--label', INKS[ink][0]], ['--label-on', INKS[ink][1]], ['--label-2', INKS[ink][2]]]) record.style.setProperty(k, v)
}
function etch(text) {
  const room = 46, t = text.trim().replace(/\s+/g, ' '), s = [...t]
  const line = s.length > room ? s.slice(0, room - 1).join('') + '…' : t
  document.querySelector('#etching textPath').textContent = line
}
function relabel() {
  const first = answers.topics[0]?.ink ?? 3, n = answers.topics.length
  if (step === 'topics') label(String(n), n === 1 ? 'track' : 'tracks', 3)
  else if (step === 'length') label(String(MINUTES[answers.minutes]), 'minutes', 0)
  else if (step === 'email') { const name = answers.email.split('@')[0].slice(0, 14); label(name || 'You', name ? '' : 'go here', first) }
  else if (step === 'find') label(String(MINUTES[answers.minutes]), 'minutes', first)
  else label('', '', step === 'done' || step === 'code' ? first : 3)
}

// The steps

/** Splits a heading into words that come up one by one. A screen reader still reads it as one sentence. */
function rise(node) {
  if (!node) return
  if (!node.dataset.text) { node.dataset.text = node.textContent; node.setAttribute('aria-label', node.textContent); node.replaceChildren(...node.textContent.split(' ').flatMap(t => { const w = document.createElement('span'), i = document.createElement('span'); w.className = 'w'; w.setAttribute('aria-hidden', 'true'); i.textContent = t; w.append(i); return [w, ' '] })) }
  if (!calm.matches) all('.w > span', node).forEach((i, n) => i.animate([{ transform: 'translateY(125%) rotate(7deg)' }, { transform: 'none' }], { duration: 700, delay: 120 + n * 70, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'backwards' }))
}

/** The new colour opens like an iris from the middle of the record. */
function repaint(color = getComputedStyle(document.body).getPropertyValue('--ground').trim()) {
  document.querySelector('meta[name=theme-color]').content = color
  if (calm.matches) { $('paint').style.background = color; return }
  const sheet = document.createElement('div'); sheet.style.cssText = `position:absolute;inset:0;background:${color}`
  $('paint').append(sheet)
  const x = at.x.x, y = Math.min(at.y.x, innerHeight), far = Math.hypot(Math.max(x, W - x), Math.max(y, innerHeight - y)) + 20
  sheet.animate([{ clipPath: `circle(0px at ${x}px ${y}px)` }, { clipPath: `circle(${far}px at ${x}px ${y}px)` }], { duration: 750, easing: 'cubic-bezier(.6,0,.2,1)' }).finished.then(() => { $('paint').style.background = color; sheet.remove() }, () => sheet.remove())
}

function show(name, isBack) {
  step = name
  document.body.dataset.step = name
  const section = sectionOf(name)
  for (const s of all('section')) s.hidden = s !== section
  section.scrollTop = 0
  repaint(); place(); relabel()
  arm.to = ARM[name]; out.to = name === 'done' ? 1 : name === 'code' ? .12 : 0
  $('sleeve').style.visibility = name === 'done' || name === 'code' ? 'visible' : 'hidden'
  rise(section.querySelector('h2'))
  if (!calm.matches) {
    const rest = all(':scope > :not(h1, h2, .wrong, .trap)', section)
    rest.forEach((n, i) => n.animate([{ opacity: 0, transform: `translateY(${isBack ? -30 : 40}px)` }, { opacity: 1, transform: 'none' }], { duration: 600, delay: 220 + i * 60, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'backwards' }))
    if (name === 'topics') all('.pills button').forEach((b, i) => b.animate([{ transform: `translateX(${(i % 2 ? 1 : -1) * 130}%) rotate(${i % 2 ? 9 : -9}deg)`, opacity: 0 }, { transform: 'none', opacity: 1 }], { duration: 900, delay: 180 + i * 22, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'backwards' }))
    if (name !== 'open') at.d.v += 500
  }
  // A keyboard that jumps up hides half of a phone, so there only the question gets the focus.
  const input = matchMedia('(pointer: fine)').matches && section.querySelector('textarea, input[type=email], #code')
  ;(input || section.querySelector('h2') || section.querySelector('button')).focus({ preventScroll: true })
}

const wrong = (text, name = step) => { sectionOf(name).querySelector('.wrong').textContent = text }
function next() {
  if (step === 'topics' && !answers.topics.length) return wrong('Pick at least one to go on.')
  const to = STEPS[STEPS.indexOf(step) + 1]
  try { history.pushState({ step: to }, '') } catch {}
  sound.thump(); show(to); puzzle.start()
}
/** The browser's own Back does the same as ours. */
function back() {
  if (isInvited) { isInvited = false; const h = $('ask-email'); h.textContent = 'What’s your email?'; delete h.dataset.text; h.removeAttribute('aria-label'); sectionOf('email').querySelector('.count').hidden = false; $('join').textContent = 'Press my record'; return show('open', true) }
  if (history.state?.step === step) history.back(); else show(STEPS[STEPS.indexOf(step) - 1], true) }
addEventListener('popstate', e => {
  if (step === 'done' || step === 'code' || document.body.dataset.scene) return
  const to = STEPS.slice(0, 5).includes(e.state?.step) ? e.state.step : 'open'
  show(to, STEPS.indexOf(to) < STEPS.indexOf(step))
})

function pick(button) {
  const { id } = button.dataset, had = answers.topics.findIndex(t => t.id === id)
  wrong('')
  if (had >= 0) {
    const [gone] = answers.topics.splice(had, 1)
    gone.track.w.to = 0; button.setAttribute('aria-pressed', 'false'); button.className = ''; relabel()
    return
  }
  const used = answers.topics.map(t => t.ink); let ink = Number(button.dataset.ink)
  if (used.length < 7) while (used.includes(ink)) ink = (ink + 1) % 7
  const track = { ink, w: spring(0, 130, 11) }
  answers.topics.push({ id, name: button.textContent, ink, track })
  button.setAttribute('aria-pressed', 'true'); button.className = 'ink-' + ink
  sound.pluck(answers.topics.length - 1); relabel()
  const land = () => { if (!answers.topics.some(t => t.track === track)) return; tracks.push(track); track.w.to = 1; at.d.v += at.d.x * 1.1; turn.speed += 500 }
  const b = button.getBoundingClientRect()
  if (calm.matches) land(); else flying.push({ from: { x: b.x + b.width / 2, y: b.y + b.height / 2 }, x: b.x, y: b.y, r: 26, ink, t: 0, to: land })
}

function setMinutes(n) {
  n = clamp(n, 0, 8)
  const isNew = n !== answers.minutes
  answers.minutes = n; $('minutes').value = n; $('minutes').setAttribute('aria-valuetext', `${MINUTES[n]} minutes`)
  document.querySelector('.figure b').textContent = MINUTES[n]; document.querySelector('.quip').textContent = QUIPS[n]
  if (!isNew) return
  if (step === 'length') {
    relabel(); place(); sound.pluck(n)
    if (!calm.matches) { document.querySelector('.figure b').animate([{ transform: 'scale(1.18) rotate(-3deg)' }, { transform: 'none' }], { duration: 350, easing: 'cubic-bezier(.16,1,.3,1)' }); navigator.vibrate?.(8) }
  }
}

const isEmail = text => text.length <= 254 && /^[\w.!#$%&'*+/=?^`{|}~-]{1,64}@([a-z\d]([a-z\d-]{0,61}[a-z\d])?\.)+[a-z\d]([a-z\d-]{0,61}[a-z\d])?$/i.test(text)
const wait = ms => new Promise(done => setTimeout(done, ms))
async function post(path, body) {
  if (isPreview) { await wait(600); return { next: 'code' } }
  let r
  try { r = await fetch('/api/' + path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Feed': '1' }, body: JSON.stringify(body) }) } catch { throw new Error('Deepcut can’t be reached. Check your internet and try again.') }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.needs ? 'The terms have just changed. Load this page again.' : data.error || 'That didn’t work. Try again in a moment.')
  return data
}
/** While a code is on its way. Phones throw a tab away while someone looks for the code in their mail, and then the page starts again. */
const waiting = {
  get() { try { const kept = JSON.parse(sessionStorage['deepcut.waiting']); return Date.now() - kept.at < 10 * 60e3 && Array.isArray(kept.topics) && isEmail(kept.email) ? kept : null } catch { return null } },
  set() { try { sessionStorage['deepcut.waiting'] = JSON.stringify({ email: answers.email, at: Date.now(), topics: answers.topics.map(t => t.id), minutes: answers.minutes, find: answers.find, helps: $('helps').checked, isInvited }) } catch {} },
  end() { try { sessionStorage.removeItem('deepcut.waiting') } catch {} },
}
/** The answer to the puzzle that keeps programs out. It is looked for while the questions are answered, so nobody waits for it. */
const puzzle = {
  start() {
    if (isPreview || this.answer && Date.now() - this.at < 50 * 60e3) return
    this.at = Date.now()
    this.answer = fetch('/api/early/puzzle').then(r => r.ok ? r.json() : Promise.reject(r)).then(given => new Promise((done, fail) => {
      const thread = new Worker('/early/robot.js')
      thread.onmessage = e => { done(e.data); thread.terminate() }; thread.onerror = fail; thread.postMessage(given)
    }))
    this.answer.catch(() => { this.answer = null })
  },
  /** Each answer works once. */
  async take() {
    this.start(); const { answer } = this
    try { return await answer } catch { throw new Error('Deepcut can’t be reached. Check your internet and try again.') } finally { this.answer = null }
  },
}
let isSending = false, isInvited = false         // isInvited: came with an invitation, so there are no questions
async function join() {
  if (isSending) return
  const email = $('email').value.trim()
  if (!isEmail(email)) { wrong('Type an email address, such as name@example.com.'); return $('email').focus() }
  if (!$('agree').checked) { wrong('Tick the first box to go on.'); return $('agree').focus() }
  isSending = true; wrong(''); turn.speed = 1500
  try {
    const { next } = isInvited ? { next: 'code' } : await post('early', { email, topics: answers.topics.map(t => t.id), minutes: MINUTES[answers.minutes], find: answers.find.trim().replace(/\s+/g, ' '), adult_and_agreed: true, site: $('site').value, answer: await puzzle.take() })
    if (isInvited) await post('account/code', { email })
    answers.email = email
    if (next === 'code') waiting.set()
    sentTo(email)
    await document.fonts.ready
    drawSleeve($('sleeve').getContext('2d'), 1000)
    try { history.replaceState({ step: 'done' }, '') } catch {}
    await welcome()
    sleeveIn(next === 'code' ? 'code' : 'done')
  } catch (error) { wrong(error.message, 'email') } finally { isSending = false }
}
function sentTo(email) {
  $('lost').textContent = `Nothing there? Look in your spam folder.${isInvited ? ' If this email isn’t invited yet, no code comes.' : ''}`
  $('mine').textContent = $('sent-to').textContent = email
}
/** The page started again while a code was on its way: the same record, and the field for the code. */
async function goOn(kept) {
  step = 'code'
  for (const id of kept.topics) { const b = all('.pills button').find(b => b.dataset.id === id); if (b) pick(b) }
  flying.length = 0; tracks = answers.topics.map(t => t.track); tracks.forEach(t => t.w.set(1)); isStale = true
  setMinutes(Number(kept.minutes) || 0); answers.find = String(kept.find ?? ''); answers.email = $('email').value = kept.email
  $('agree').checked = true; $('helps').checked = kept.helps === true; isInvited = kept.isInvited === true
  sentTo(kept.email)
  await document.fonts.ready
  drawSleeve($('sleeve').getContext('2d'), 1000)
  try { history.replaceState({ step: 'done' }, '') } catch {}
  sleeveIn('code')
}
function sleeveIn(name) {
  sound.thump(); show(name)
  if (name === 'done') { out.set(-.02); out.to = 1; setTimeout(burst, calm.matches ? 0 : 350) } else { $('code').value = ''; wrong(isPreview ? 'This is a preview: type any 8 digits.' : '') }
  const { s, left, top } = sleeve, still = `translate(${left}px,${top}px) scale(${s / 1000})`
  $('sleeve').style.transform = still
  at.x.set(at.x.to); at.y.set(at.y.to); at.d.set(at.d.to)
  if (!calm.matches) {
    const from = `translate(${left - W}px,${top + 200}px) rotate(-40deg) scale(${s / 1000})`
    $('sleeve').animate([{ transform: from }, { transform: still }], { duration: 900, easing: 'cubic-bezier(.16,1,.3,1)' })
    record.animate([{ opacity: 0 }, { opacity: 0, offset: .7 }, { opacity: 1 }], 900)
  }
}

// Between the steps. Each scene is a colour, a few big words and a place for the record. A tap or a key goes on at once.

let skip = () => {}
const beats = n => new Promise(done => { const t = setTimeout(done, n * 480); skip = () => { clearTimeout(t); done('skipped') } })
$('scene').addEventListener('click', () => skip()); addEventListener('keydown', e => { if (document.body.dataset.scene && e.key !== 'Tab' && !e.repeat) { e.preventDefault(); skip() } })
function words_(text, ink) {
  const p = document.querySelector('#scene p'); p.textContent = text; delete p.dataset.text; $('scene').style.setProperty('--say', INKS[ink][1]); rise(p)
  all('.w > span', p).forEach(w => w.getAnimations().forEach(a => a.updatePlaybackRate(1.7)))
}
/** What Deepcut is, while the code is on its way. */
async function welcome() {
  const first = answers.topics[0]?.ink ?? 3
  const right = () => isWide() ? { d: H * 1.25, x: W * .84, y: H * .86 } : { d: W * 1.35, x: W * .74, y: H * .92 }, left = () => isWide() ? { d: H * 1.5, x: W * .6, y: H * 1.34 } : { d: W * 1.7, x: W * .2, y: H * 1.06 }
  const low = () => isWide() ? { d: H * .8, x: W * .8, y: H * .68 } : { d: W * .9, x: W * .5, y: H * .74 }
  document.activeElement?.blur(); document.body.dataset.scene = 'welcome'; $('scene').className = ''; $('scene').hidden = false
  for (const [text, ink, where] of [['Welcome to Deepcut.', 0, right], ['You pick the topics. We dig.', 6, left], ['Every video says why it’s there.', 2, right], ['Rate one, and the next ones fit better.', 3, low]]) {
    act = where; place(); label('', '', first); repaint(INKS[ink][0]); words_(text, ink); sound.thump(); turn.speed += 700; at.d.v += 900
    if (await beats(calm.matches ? 5 : 4.5) === 'skipped') break
  }
  act = null; $('scene').hidden = true; delete document.body.dataset.scene
}

let isPlaying = false
async function play() {
  const code = $('code').value.replace(/\D/g, '')
  if (isPlaying) return
  if (code.length !== 8) { wrong('The code has 8 digits.'); return $('code').focus() }
  isPlaying = true; wrong('')
  try { await post('account/session', { email: answers.email, code, agreed: document.body.dataset.terms, helps: $('helps').checked }) } catch (error) {
    isPlaying = false; $('code').value = ''; out.to = .12; wrong(error.message); $('code').focus()
    if (!calm.matches) document.querySelector('section[data-step=code] #code').animate([0, -16, 14, -9, 6, 0].map(x => ({ transform: `translateX(${x}px)` })), 380)
    return
  }
  waiting.end(); await dive(); isPlaying = false
}

/** The code was right: the record leaves its sleeve, the needle comes down, and we go in. Ends on the colour that the app begins with. */
async function dive() {
  const ink = answers.topics[0]?.ink ?? 3, colors = [...new Set([...answers.topics.map(t => t.ink), 0, 3, 6, 2, 1])], stage = $('dive'), box = $('scene')
  document.activeElement?.blur(); document.body.dataset.scene = 'needle'; box.className = 'middle'; box.hidden = false; box.firstElementChild.textContent = ''
  const finish = () => {
    if (!isPreview) { try { sessionStorage['deepcut.arrive'] = ink } catch {} return location.assign('/') }
    stage.hidden = box.hidden = true; act = null; $('stage').style.visibility = record.style.visibility = $('arm').style.visibility = 'visible'
    const end = document.createElement('div'), h = document.createElement('h2'), again = document.createElement('button'); end.className = 'end'; end.style.cssText = `background:${INKS[ink][0]};color:${INKS[ink][1]};--ink:${INKS[ink][1]};--ground:${INKS[ink][0]}`
    h.textContent = 'Your feed opens here.'; again.className = 'solid'; again.textContent = 'Play it again'; again.onclick = () => { end.remove(); dive() }; end.append(h, again); document.body.append(end)
  }
  if (calm.matches) { stage.hidden = false; const x = stage.getContext('2d'); stage.width = stage.height = 2; x.fillStyle = INKS[ink][0]; x.fillRect(0, 0, 2, 2); box.style.cssText = ''; words_('You’re in. Welcome to Deepcut.', ink); box.firstElementChild.style.color = INKS[ink][1]; await beats(4); return finish() }
  const { s, left, top } = sleeve
  out.to = 0; at.x.set(at.x.x + out.x * s * .44); out.set(0)
  act = () => ({ x: W / 2, y: H * .5, d: Math.min(W * .86, H * .8) }); place(); label('', '', ink)
  $('sleeve').animate([{ transform: `translate(${left}px,${top}px) scale(${s / 1000})` }, { transform: `translate(${left - W * .8}px,${top + H * .5}px) rotate(-50deg) scale(${s / 1000})` }], { duration: 620, easing: 'cubic-bezier(.5,0,.8,.4)', fill: 'forwards' }).finished.then(a => { $('sleeve').style.visibility = 'hidden'; a.cancel() })
  arm.set(64); SPEED.code = 200
  await wait(520); arm.to = 36; await wait(620); sound.thump(); at.d.v -= 1400; turn.speed = 900; await wait(260)
  // Inside. Rings of their colours come out of the middle, ever faster, with sleeves and small records between them.
  const dots = Math.min(1.5, devicePixelRatio || 1), w = W, h = innerHeight, far = Math.hypot(w, h) / 2, near = Math.min(w * .47, h * .4); stage.width = w * dots; stage.height = h * dots
  const pen = stage.getContext('2d'), sleeves = [0, 1, 2, 3, 4].map(i => { const c = document.createElement('canvas'); c.width = c.height = 260; const keep = answers.topics, find = answers.find; answers.topics = [{ id: 'x' + i, ink: colors[i % colors.length], name: '' }, { id: 'y', ink: colors[(i + 1) % colors.length], name: '' }]; answers.find = ['Deep', 'Long', 'Odd', 'Old', 'Good'][i]; try { drawSleeve(c.getContext('2d'), 260) } finally { answers.topics = keep; answers.find = find } return c })
  const things = Array.from({ length: 22 }, (_, i) => ({ a: i * 2.4, at: i / 22, i })), began = performance.now(), WIDE = .3, LAST = 4.55
  let isOver = false, leave = 0
  const says = [[0, 'No Shorts.'], [.96, 'No autoplay.'], [1.92, 'You’re free.'], [3.1, 'Welcome to Deepcut.']]
  skip = () => { leave ||= (performance.now() - began) / 1000 }
  stage.hidden = false; $('stage').style.visibility = record.style.visibility = $('arm').style.visibility = 'hidden'
  await new Promise(done => (function ring(now) {
    const t = Math.max(0, (now - began) / 1000), go = t * .9 + t * t * .16
    while (says.length && t >= says[0][0]) { const [, text] = says.shift(); words_(text, 1); sound.thump() }
    if (t > LAST) leave ||= t
    pen.setTransform(dots, 0, 0, dots, 0, 0); pen.clearRect(0, 0, w, h); pen.save(); pen.translate(w / 2, H / 2)
    const open = clamp(t / .5); if (open < 1) { pen.beginPath(); pen.arc(0, 0, mix(near * .5, far + 20, open * open), 0, 7); pen.clip() }
    const shift = Math.floor(go / WIDE), rest = go / WIDE - shift, n = Math.ceil(Math.log(far / near) / WIDE) + 2
    for (let i = n; i >= 0; i--) {
      const r = near * Math.exp((i + rest - 1) * WIDE), color = ((i - shift) % colors.length + colors.length * 999) % colors.length
      pen.fillStyle = INKS[colors[color]][0]; pen.beginPath(); pen.arc(0, 0, r * Math.exp(WIDE), 0, 7); pen.fill()
      for (let g = 1; g < 7; g++) { pen.strokeStyle = g % 2 ? 'rgba(0,0,0,.2)' : 'rgba(255,255,255,.18)'; pen.lineWidth = r * .006; pen.beginPath(); pen.arc(0, 0, r * Math.exp(WIDE * g / 7), 0, 7); pen.stroke() }
      pen.strokeStyle = '#17131a'; pen.lineWidth = r * .022; pen.beginPath(); pen.arc(0, 0, r * Math.exp(WIDE), 0, 7); pen.stroke()
    }
    for (const o of things) {
      const k = (o.at + go * .42) % 1, r = near * .7 * Math.exp(k * 2.1), size = near * .09 * Math.exp(k * 2.4), a = o.a + go * .35
      pen.save(); pen.translate(Math.cos(a) * r, Math.sin(a) * r); pen.rotate(a * 2 + go)
      if (o.i % 2) pen.drawImage(sleeves[o.i % 5], -size, -size, size * 2, size * 2)
      else { pen.fillStyle = '#17131a'; pen.beginPath(); pen.arc(0, 0, size, 0, 7); pen.fill(); pen.fillStyle = INKS[colors[o.i % colors.length]][0]; pen.beginPath(); pen.arc(0, 0, size * .38, 0, 7); pen.fill(); pen.strokeStyle = 'rgba(255,255,255,.35)'; pen.lineWidth = size * .07; pen.beginPath(); pen.arc(0, 0, size * .7, .2, 1); pen.stroke() }
      pen.restore()
    }
    pen.fillStyle = '#0b090c'; pen.beginPath(); pen.arc(0, 0, near * (1 + .03 * Math.max(0, 1 - t / .48 % 1 * 2.4)), 0, 7); pen.fill()
    if (leave) { const q = clamp((t - leave) / .6); pen.fillStyle = INKS[ink][0]; pen.beginPath(); pen.arc(0, 0, (far + 30) * q * q, 0, 7); pen.fill(); if (q > .25) box.hidden = true; if (q === 1) isOver = true }
    pen.restore()
    if (isOver) done(); else requestAnimationFrame(ring)
  })(began))
  finish()
}

async function share() {
  const link = { title: 'Deepcut early access', text: 'A YouTube feed for the deep cuts.', url: location.origin + '/early' }
  if (isPreview) return wrong('On deepcut.page this sends the link to a friend.')
  try { if (navigator.share) return await navigator.share(link); await navigator.clipboard.writeText(link.url); wrong('The link is copied.') } catch (e) { if (e.name !== 'AbortError') wrong(link.url) }
}
function save() {
  if (isPreview) return wrong('On deepcut.page this saves the picture of your record.')
  poster().toBlob(blob => { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'my-deepcut-record.png'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 20000) }, 'image/png')
}

// Listening

$('code').addEventListener('input', () => { const n = $('code').value.replace(/\D/g, '').length; wrong(''); out.to = .12 + n / 8 * .88; sound.pluck(n); turn.speed += 160; if (n === 8) play() })
$('code').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); play() } })
$('play').addEventListener('click', play)
$('other').addEventListener('click', () => { waiting.end(); show('email', true) })
$('again').addEventListener('click', async () => {
  $('again').disabled = true
  try { await post('account/code', { email: answers.email }); waiting.set(); wrong('A new code is on its way. Only the newest one works.') } catch (error) { wrong(error.message) }
  setTimeout(() => { $('again').disabled = false }, 30000)
})
function enterInvited() {
  isInvited = true
  const h = $('ask-email'); h.textContent = 'You’re invited. What’s your email?'; delete h.dataset.text
  sectionOf('email').querySelector('.count').hidden = true; $('join').textContent = 'Send my code'
  show('email')
}
$('invited').addEventListener('click', e => { e.preventDefault(); try { history.pushState({ step: 'email' }, '') } catch {} enterInvited() })
document.querySelector('.loud').addEventListener('click', e => { if (!sound.isOn()) $('sound').click(); e.target.hidden = true })

for (const b of all('.next, .skip')) b.addEventListener('click', () => { if (b.matches('.skip')) { $('find').value = answers.find = ''; etch('') } next() })
for (const b of all('.back:not(.skip, [id])')) b.addEventListener('click', back)
for (const b of all('.pills button')) b.addEventListener('click', () => pick(b))
$('minutes').addEventListener('input', e => { setMinutes(Number(e.target.value)); turn.speed += 300 })
$('find').addEventListener('input', e => { answers.find = e.target.value; etch(answers.find); at.d.v += 60 })
$('find').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); next() } })
$('email').addEventListener('input', e => { answers.email = e.target.value.trim(); wrong(''); relabel(); at.d.v += 60 })
$('agree').addEventListener('change', () => wrong(''))
document.querySelector('form').addEventListener('submit', e => { e.preventDefault(); if (step === 'email') join() })
$('share').addEventListener('click', share)
$('save').addEventListener('click', save)
$('sound').addEventListener('click', () => { sound.toggle(); $('sound').setAttribute('aria-pressed', sound.isOn()) })
for (const target of [window, window.visualViewport]) target?.addEventListener('resize', () => { place(true); if (step === 'done' || step === 'code') $('sleeve').style.transform = `translate(${sleeve.left}px,${sleeve.top}px) scale(${sleeve.s / 1000})` })

// The opening: the film's first two seconds

function open() {
  record.style.visibility = $('arm').style.visibility = 'visible'
  place(true); relabel(); setMinutes(4); arm.set(ARM.open)
  requestAnimationFrame(frame)
  if (calm.matches) return
  at.y.x += H * .7; at.x.x += W * .3; turn.speed = 900
  document.querySelector('.huge').animate([{ transform: 'scale(2.2) rotate(-8deg)' }, { transform: 'none' }], { duration: 480, easing: 'cubic-bezier(.16,1,.3,1)' })
  rise(document.querySelector('.sub'))
  all('section[data-step=open] > p:not(.sub)').forEach((n, i) => n.animate([{ opacity: 0, transform: 'translateY(40px)' }, { opacity: 1, transform: 'none' }], { duration: 700, delay: 650 + i * 110, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'backwards' }))
}
function hook() {
  const box = $('hook'), lines = all('i', box), timers = [], colors = [3, 2, 6, 0]
  let isOver = false
  const end = () => { if (isOver) return; isOver = true; timers.forEach(clearTimeout); box.remove(); removeEventListener('keydown', end); open() }
  box.hidden = false
  lines.forEach((line, i) => timers.push(setTimeout(() => {
    box.style.background = INKS[colors[i]][0]; box.style.color = INKS[colors[i]][1]; line.style.visibility = 'visible'
    line.animate([{ transform: 'scale(1.7) rotate(-5deg)' }, { transform: 'none' }], { duration: 240, easing: 'cubic-bezier(.16,1,.3,1)' })
  }, i * 480)))
  timers.push(setTimeout(end, 4 * 480 + 260))
  box.addEventListener('pointerdown', end); addEventListener('keydown', end)
}
try { history.replaceState({ step: 'open' }, '') } catch {}
$('paint').style.background = '#f2542d'
const kept = isPreview ? null : waiting.get()
// Who comes back with the same link the next day wants their feed, not the questions once more.
const feed = $('mine-already')                  // not there when the browser kept this page from before it had one
try { if (feed && !isPreview && localStorage.getItem('deepcut.account')) { feed.hidden = false; sectionOf('open').classList.add('known') } } catch {}
if (kept) { open(); goOn(kept) } else if (location.hash === '#invited') { open(); enterInvited() } else if (calm.matches) open(); else Promise.race([document.fonts.load('900 20px Besley'), new Promise(done => setTimeout(done, 1200))]).then(hook, hook)
