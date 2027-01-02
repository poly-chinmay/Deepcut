// What makes the page feel alive: records that turn, colour that spreads from where you press, and things that land.
// Everything here is only to look at. With reduced motion, or the records stopped in the footer, nothing of it happens.

const EASE = 'cubic-bezier(.16, 1, .3, 1)'
const less = matchMedia('(prefers-reduced-motion: reduce)')
const isStill = () => less.matches || store.get('still', x => x === true, false)
const move = (node, frames, options) => isStill() ? null : node.animate(frames, { easing: EASE, ...options })

/** The screens where you tell Deepcut something are one flat colour. The others have a black floor, so that the records shine. */
const FLOODS = { ask: 4, taste: 0, test: 3, account: 2, signin: 0 }
const floor = () => state.view in FLOODS ? `flood ink-${FLOODS[state.view]}` : ''

/** A layer over the page for things that fly. Nobody can press it, and screen readers don't meet it. */
const air = h('div', { id: 'air', 'aria-hidden': 'true' })
document.body.append(air)
/** Takes a node away after its motion. The clock is for a page in the background, where motion stands still. */
const throwAway = (node, motion) => motion ? Promise.race([motion.finished.catch(() => {}), new Promise(done => setTimeout(done, 2500))]).then(() => node.remove()) : node.remove()
const middle = node => { const { left, top, width, height } = node.getBoundingClientRect(); return [left + width / 2, top + height / 2] }
const inkIn = node => node?.closest('[class*="ink-"]')?.className.match(/ink-\d/)?.[0] ?? 'ink-3'

// Colour that spreads

let pressed = null         // where the last press was, so that colour can start there
addEventListener('pointerdown', event => { pressed = { at: [event.clientX, event.clientY], time: performance.now() } }, { capture: true, passive: true })
const startPoint = () => pressed && performance.now() - pressed.time < 1000 ? pressed.at : [innerWidth / 2, 0]

/** Behind the page, a circle of colour grows from where you pressed. isBrief: it goes back again. */
function spread(color, [x, y], isBrief) {
  if (isStill()) return
  const pool = h('div', { class: 'pool' }), far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))
  pool.style.background = color
  document.body.append(pool)
  const circle = r => `circle(${r}px at ${x}px ${y}px)`
  return throwAway(pool, move(pool, isBrief ? [{ clipPath: circle(0) }, { clipPath: circle(far * .6), opacity: 1, offset: .45 }, { clipPath: circle(far), opacity: 0 }] : [{ clipPath: circle(0) }, { clipPath: circle(far) }], isBrief ? { duration: 900, easing: 'linear' } : { duration: 550 }))
}

/** Draws another screen. Its floor spreads from the button that led there, over the floor of the last one. */
function changeScreen(run) {
  const { body } = document, before = getComputedStyle(body).backgroundColor
  run()
  const after = getComputedStyle(body).backgroundColor
  if (isStill() || before === after) return
  body.style.background = before
  spread(after, startPoint()).then(() => { body.style.background = '' })
}

/** The page opens like the hole of a record that grows, after signing in. */
function openUp() {
  const root = document.documentElement
  if (!root.classList.contains('arriving')) return
  const ink = inkIn(root)
  root.className = ''
  if (isStill()) return
  const hole = h('div', { class: `hole ${ink}` })
  air.append(hole)
  const size = Math.hypot(innerWidth, innerHeight) + 200
  throwAway(hole, hole.animate([{ width: '0px', height: '0px' }, { width: size + 'px', height: size + 'px' }], { duration: 1100, easing: 'cubic-bezier(.7, 0, .2, 1)', fill: 'forwards' }))
}
setTimeout(openUp, 4000)        // also when nothing came

/** The bar of a phone's browser takes the colour of the top of the page. */
function paintBar() {
  const [top, page] = [$('side'), document.body].map(node => getComputedStyle(node).backgroundColor)
  document.querySelector('meta[name=theme-color]').content = /, 0\)$/.test(top) ? page : top
}

// Records

const turning = new Set()  // the records on screen
let rollFrom = null
const roll = () => {
  rollFrom = null
  if (!isStill()) for (const disc of turning) disc.style.rotate = scrollY * .35 + 'deg'
}
/** Scrolling turns the records, as if the page ran over them. */
addEventListener('scroll', () => { rollFrom ??= requestAnimationFrame(roll) }, { passive: true })

const landing = new IntersectionObserver(entries => {
  let turn = 0
  for (const { target, isIntersecting } of entries) {
    const disc = target.querySelector('.groove')
    if (!disc) continue
    isIntersecting ? turning.add(disc) : turning.delete(disc)
    if (isIntersecting && !target.hasLanded) land(target, turn++)
  }
})

/** A card comes up from below, and its record rolls out of the sleeve. */
function land(item, turn = 0) {
  item.hasLanded = true
  const delay = Math.min(turn, 8) * 55, disc = item.querySelector('.disc'), inside = item.querySelector('.album') ? -10 : -26      // an album's record is nearly as wide as its sleeve
  move(item, [{ transform: 'translateY(56px)' }, { transform: 'none' }], { duration: 700, delay, fill: 'backwards' })
  if (disc) move(disc, [{ transform: `translateX(${inside}%) rotate(-200deg)` }, { transform: 'none' }], { duration: 1100, delay: delay + 120, fill: 'backwards' })
}

/** Watches the cards of a screen that was just drawn. Those on screen land at once, so they don't show up in place first. */
function watchLanding(root) {
  for (const disc of turning) if (!disc.isConnected) turning.delete(disc)
  const items = [...root.querySelectorAll('.grid:not(.lead) > li, .paths li')]
  let turn = 0
  for (const item of items.slice(0, 30)) if (!item.hasLanded && item.getBoundingClientRect().top < innerHeight) land(item, turn++)
  for (const item of items) landing.observe(item)
}

/** For a screen that was just drawn. */
const comeAlive = () => { watchLanding($('view')); paintBar() }

/** One happy turn of a card's record, out of its sleeve and back. */
function spin(card) {
  const disc = card?.querySelector('.disc')
  if (disc) move(disc, [{ transform: 'none' }, { transform: 'translateX(14%) rotate(400deg)', offset: .55 }, { transform: 'rotate(720deg)' }], { duration: 1300 })
}

/** The arm of the record player. It goes down on the first record. */
function arm() {
  const draw = (stroke, width) => svg('path', { d: 'M97 4L95.5 25L90.5 31.5', fill: 'none', stroke, 'stroke-width': width, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' })
  return svg('svg', { class: 'arm', viewBox: '0 0 100 41.6' }, draw('#0d0a0f', 2.1), draw('#f7f2f9', 1.1),
    svg('circle', { cx: 97, cy: 4, r: 2.9, fill: '#0d0a0f' }), svg('circle', { cx: 97, cy: 4, r: 2.1, fill: '#f7f2f9' }),
    svg('path', { d: 'M91.9 29.8l-3.4 4.4', stroke: '#0d0a0f', 'stroke-width': 3.6 }), svg('path', { d: 'M91.7 30.1l-3 3.9', stroke: '#f7f2f9', 'stroke-width': 2.4 }))
}

// What you press

/** Rings and small records fly from a button, in the colour of its card. */
function burst(node) {
  if (isStill()) return
  const [x, y] = middle(node), ink = inkIn(node), inks = [ink, 'ink-0', 'ink-3', 'ink-2', 'ink-6', ink]
  const put = (kind, ink) => { const part = h('i', { class: `${kind} ${ink}` }); part.style.left = x + 'px'; part.style.top = y + 'px'; air.append(part); return part }
  for (const delay of [0, 110]) { const ring = put('ring', ink); throwAway(ring, move(ring, [{ transform: 'scale(.2)', opacity: 1 }, { transform: `scale(${delay ? 3 : 4.4})`, opacity: 0 }], { duration: 750, delay, fill: 'backwards' })) }
  for (let i = 0; i < 14; i++) {
    const way = (i + Math.random() * .6) / 14 * 2 * Math.PI, far = 70 + Math.random() * 90, size = .5 + Math.random() * .8
    const to = (part, drop) => `translate(${Math.cos(way) * far * part}px, ${Math.sin(way) * far * part + drop}px)`
    const mini = put('mini', inks[i % inks.length])
    throwAway(mini, move(mini, [{ transform: `scale(${size * .3})`, easing: EASE }, { transform: `${to(1, -24)} scale(${size}) rotate(200deg)`, offset: .5, opacity: 1, easing: 'ease-in' }, { transform: `${to(1.25, 90)} scale(${size * .6}) rotate(500deg)`, opacity: 0 }], { duration: 1000 + Math.random() * 350, easing: 'linear' }))
  }
}

/** A copy of a card's sleeve and record, loose from the page. */
function copyOf(tile) {
  const { left, top, width } = tile.getBoundingClientRect(), copy = h('div', { class: tile.className + ' loose' })
  copy.append(...[...tile.childNodes].map(node => node.cloneNode(true)))
  copy.style.cssText = tile.style.cssText
  Object.assign(copy.style, { left: left + 'px', top: top + 'px', width: width + 'px' })
  air.append(copy)
  return copy
}

/** Saved: the record flies to Saved in the menu. */
function flyToSaved(card) {
  const tile = card?.querySelector('.tile'), goal = document.querySelector('#nav [data-view=saved]')
  if (isStill() || !tile || !goal?.checkVisibility()) return
  const [x, y] = middle(tile), [toX, toY] = middle(goal), copy = copyOf(tile)
  const inView = toY > -40 && toY < innerHeight + 40
  throwAway(copy, move(copy, [{ transform: 'none' }, { transform: `translate(${(toX - x) * .2}px, -40px) scale(.7) rotate(-8deg)`, offset: .35 }, { transform: `translate(${toX - x}px, ${(inView ? toY : -60) - y}px) scale(.06) rotate(20deg)` }], { duration: 850, easing: 'cubic-bezier(.5, 0, .3, 1)' }))
  if (inView) move(goal, [{ transform: 'none' }, { transform: 'scale(1.25)', offset: .3 }, { transform: 'none' }], { duration: 450, delay: 760 })
}

/** Not for me: the record drops off the page. */
function dropOut(tile) {
  if (isStill() || !tile) return
  const copy = copyOf(tile)
  throwAway(copy, move(copy, [{ transform: 'none' }, { transform: 'translateY(-18px) rotate(-3deg)', offset: .25, easing: 'cubic-bezier(.5, 0, .9, .5)' }, { transform: `translateY(${innerHeight}px) rotate(24deg)` }], { duration: 750, easing: 'ease-out' }))
}

/** Movement that goes on by itself can be stopped here, also without changing the whole device. */
function drawStill() {
  const isOff = store.get('still', x => x === true, false)
  document.documentElement.toggleAttribute('data-still', isOff)
  $('still').hidden = less.matches
  $('still').textContent = isOff ? 'Let the records turn' : 'Stop the records'
}
$('still').addEventListener('click', () => { store.set('still', !store.get('still', x => x === true, false)); drawStill() })
less.addEventListener('change', drawStill)
drawStill()
