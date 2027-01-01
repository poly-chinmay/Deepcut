// Small helpers every other file uses: safe localStorage and DOM building.

const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v)

const store = {
  /** Reads a value, or gives the fallback when it is missing, broken or the wrong shape. */
  get(key, isValid, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem('deepcut.' + key))
      return isValid(value) ? value : fallback
    } catch { return fallback }
  },
  /** Storage can be full or blocked. The page still works then, it just forgets. */
  set(key, value) {
    const save = () => localStorage.setItem('deepcut.' + key, JSON.stringify(value))
    try { save() } catch {
      // The saved feed is by far the largest thing here and can be fetched again, so it makes room for the rest.
      try { localStorage.removeItem('deepcut.cache'); if (key !== 'cache') save() } catch {}
    }
  },
}

const $ = id => document.getElementById(id)

/** Makes an element. Strings become text nodes, so data can never turn into markup. */
function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag)
  for (const [name, value] of Object.entries(attrs)) {
    if (name === 'onclick') node.addEventListener('click', value)
    else if (value !== undefined) node.setAttribute(name, value)
  }
  node.append(...children)
  return node
}
