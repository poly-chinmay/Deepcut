// Small helpers every other file uses: safe storage, the browser's history, and DOM building.

const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v)
const isIds = v => Array.isArray(v) && v.every(x => typeof x === 'string')

const store = {
  memory: {},      // used when localStorage is blocked, as in a sandboxed frame, or full
  /** Reads a value, or gives the fallback when it is missing, broken or the wrong shape. */
  get(key, isValid, fallback) {
    try {
      const value = JSON.parse(this.memory[key] ?? localStorage.getItem('deepcut.' + key))
      return isValid(value) ? value : fallback
    } catch { return fallback }
  },
  set(key, value) {
    const text = JSON.stringify(value)
    const save = () => localStorage.setItem('deepcut.' + key, text)
    try {
      // The last feed is by far the largest thing here and can be fetched again, so it makes room for the rest.
      try { save() } catch { localStorage.removeItem('deepcut.seen'); if (key !== 'seen') save() }
      delete this.memory[key]
    } catch { this.memory[key] = text }
  },
  remove(key) {
    delete this.memory[key]
    try { localStorage.removeItem('deepcut.' + key) } catch {}
  },
  /** The names that start like this, in alphabetical order. */
  keys(start) {
    const names = Object.keys(this.memory)
    try { names.push(...Object.keys(localStorage).filter(name => name.startsWith('deepcut.')).map(name => name.slice(8))) } catch {}
    return [...new Set(names)].filter(name => name.startsWith(start)).sort()
  },
}

/** What this tab shows, kept in its history entry, so Back from a video returns to the same place. */
const place = {
  get() { return isObject(history.state) ? history.state : {} },
  push(value) { try { history.pushState(value, '') } catch {} },
  update(value) { try { history.replaceState({ ...this.get(), ...value }, '') } catch {} },
}

const $ = id => document.getElementById(id)

const EMOJI = /(?:(?![©®™])\p{Extended_Pictographic}|\p{Regional_Indicator})(?:[\ufe0f\p{Emoji_Modifier}]|\u200d\p{Extended_Pictographic})*|\p{Emoji_Modifier}|[\ufe0f\u20e3]/gu     // a joiner outside an emoji stays: Hindi and Persian need it
/** Deepcut shows no emoji, also not the ones in YouTube titles. The data keeps them, because the engine reads them as hype. */
function noEmoji(text) {
  const plain = text.replace(EMOJI, '')
  if (plain === text) return text
  return plain.trim() ? plain.replace(/ {2,}/g, ' ') : 'Untitled'
}

/** Makes an element. Strings become text nodes, so data can never turn into markup. */
function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag)
  if (tag === 'ul' || tag === 'ol') node.setAttribute('role', 'list')          // Safari stops calling a list without bullets a list
  for (const [name, value] of Object.entries(attrs)) {
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value)
    else if (name.startsWith('aria-') || typeof value !== 'boolean') { if (value !== undefined) node.setAttribute(name, typeof value === 'string' && name !== 'value' ? noEmoji(value) : value) }
    else node.toggleAttribute(name, value)
  }
  node.append(...children.flat().filter(child => child || child === 0).map(child => typeof child === 'string' ? noEmoji(child) : child))
  return node
}

const button = (label, onclick, attrs = {}) => h('button', { type: 'button', onclick, ...attrs }, label)

/** A labelled field with a button. Not a form: a sandboxed frame, where the demo can live, blocks those. */
function field(label, name, run, input, attrs) {
  input.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.isComposing) run() })
  return h('div', { class: 'line', ...attrs }, h('label', { for: input.id }, label), h('div', {}, input, button(name, run, { class: 'solid' })))
}

function emptyState(title, text, action, onclick) {
  return h('div', { class: 'empty' }, h('h2', {}, title), h('p', {}, text), action && button(action, onclick, { class: 'solid' }))
}
