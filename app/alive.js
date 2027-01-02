// What makes the page feel alive: records that turn, colour that spreads from where you press, and things that land.
// Everything here is only to look at. With reduced motion, or the records stopped in the footer, nothing of it happens.

const EASE = 'cubic-bezier(.16, 1, .3, 1)'
const less = matchMedia('(prefers-reduced-motion: reduce)')
const isStill = () => less.matches || store.get('still', x => x === true, false)
const move = (node, frames, options) => isStill() ? null : node.animate(frames, { easing: EASE, ...options })

/** Each screen has an ink of its own. The feed, Tonight, Ask and a path take the one of their first video instead, and Topics that of the last pick. */
const INK_OF = { topics: 0, learn: 1, saved: 5, find: 6, ask: 4, taste: 0, test: 3, account: 2, signin: 0 }
const floor = () => {
  const last = state.view === 'topics' && state.settings.picks.at(-1)
  return `flood ink-${last ? inkOf(last) : INK_OF[state.view] ?? 3}`
}

/** A layer over the page for things that fly. Nobody can press it, and screen readers don't meet it. */
const air = h('div', { id: 'air', 'aria-hidden': 'true' })
document.body.append(air)
/** Takes a node away after its motion. The clock is for a page in the background, where motion stands still. */
const throwAway = async (node, motion) => {
  if (motion) await Promise.race([motion.finished.catch(() => {}), new Promise(done => setTimeout(done, 2500))])
  node.remove()
}
const middle = node => { const { left, top, width, height } = node.getBoundingClientRect(); return [left + width / 2, top + height / 2] }
const inkIn = node => node?.closest('[class*="ink-"]')?.className.match(/ink-\d/)?.[0] ?? 'ink-3'

// Colour that spreads

let pressed = null         // where the last press was, so that colour can start there
addEventListener('pointerdown', event => { pressed = { at: [event.clientX, event.clientY], time: performance.now() } }, { capture: true, passive: true })
const startPoint = () => pressed && performance.now() - pressed.time < 1000 ? pressed.at : [innerWidth / 2, 0]

/** Behind the page, a circle of colour grows from where you pressed. */
function spread(color, [x, y]) {
  const pool = h('div', { class: 'pool' }), far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))
  pool.style.background = color
  document.body.append(pool)
  const circle = r => `circle(${r}px at ${x}px ${y}px)`
  return throwAway(pool, move(pool, [{ clipPath: circle(0) }, { clipPath: circle(far) }], { duration: 550 }))
}

/** Draws another screen, or this one in another ink. The new ink spreads from what was pressed. */
function changeScreen(run, from = startPoint()) {
  const { body } = document, before = getComputedStyle(body).backgroundColor
  run()
  const after = getComputedStyle(body).backgroundColor
  if (isStill() || before === after) return
  body.style.background = before
  spread(after, from).then(() => { body.style.background = '' })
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

const inSight = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) isIntersecting ? turning.add(target) : turning.delete(target)
})
function watchRecords() {
  inSight.disconnect()
  turning.clear()
  for (const disc of document.querySelectorAll('#view :is(.grid:not(.lead), .paths, .shelf, .steps) .groove')) inSight.observe(disc)
}

/** For a screen that was just drawn. */
const comeAlive = () => { watchRecords(); paintBar() }

/** Good: the record leaps out of its sleeve, turns over the card, and goes back in. */
function leap(card) {
  const disc = card.querySelector('.disc'), ink = inkIn(card.querySelector('.tile'))
  if (isStill() || !disc) return
  const from = disc.getBoundingClientRect(), box = card.getBoundingClientRect(), copy = h('div', { class: `leap ${ink}` }, h('span', { class: 'groove' }))
  const size = disc.offsetWidth, x = from.left + from.width / 2 - size / 2, y = from.top + from.height / 2 - size / 2
  Object.assign(copy.style, { left: x + 'px', top: y + 'px', width: size + 'px', height: size + 'px' })
  air.append(copy)
  disc.style.visibility = 'hidden'
  const over = `translate(${box.left + box.width / 2 - x - size / 2}px, ${-size * .12}px)`, big = Math.min(1.5, innerWidth * .8 / size)
  throwAway(copy, move(copy, [{ transform: 'translate(0, 0) scale(1) rotate(0deg)', easing: EASE }, { transform: `${over} scale(${big}) rotate(400deg)`, offset: .5, easing: 'cubic-bezier(.6, 0, .3, 1)' }, { transform: 'translate(0, 0) scale(1) rotate(720deg)' }], { duration: 1100, easing: 'linear' }))
    .then(() => { disc.style.visibility = '' })
}

/** The arm of the record player. It goes down on the first record. */
function arm() {
  const draw = (stroke, width) => svg('path', { d: 'M97 5.6L96 37L89.5 46', fill: 'none', stroke, 'stroke-width': width, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' })
  return svg('svg', { class: 'arm', viewBox: '0 0 100 66' }, draw('#18131b', 2.9), draw('#fff', 1.6),
    svg('circle', { cx: 97, cy: 5.6, r: 4.2, fill: '#18131b' }), svg('circle', { cx: 97, cy: 5.6, r: 3.2, fill: '#fff' }),
    svg('path', { d: 'M91.4 43.4l-4.6 6', stroke: '#18131b', 'stroke-width': 5 }), svg('path', { d: 'M91.1 43.8l-4 5.2', stroke: '#fff', 'stroke-width': 3.6 }))
}

// What you press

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
