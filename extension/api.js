// All talk with the feed server and the saved feed. The web demo runs the same page from saved data only.

const SERVER = 'http://127.0.0.1:8787'
const DEMO = location.protocol !== 'chrome-extension:' || Boolean(window.DEEPCUT_DEMO)

/** Errors carry offline: true when no server answered, otherwise a sentence for the user. */
async function call(method, path, body) {
  let response, data
  try {
    response = await fetch(SERVER + path, {
      method,
      headers: method === 'GET' ? {} : { 'X-Feed': '1', 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(10000),
    })
    data = await response.json()
  } catch {
    throw Object.assign(new Error('The feed server is not answering.'), { offline: true })
  }
  if (!response.ok) throw Object.assign(new Error(data?.error || 'The feed server could not do that.'), { status: response.status })
  return data
}

/** Keeps only topics and videos the page can draw, whatever the source. */
function clean({ topics, feeds }) {
  const isVideo = v => isObject(v) && typeof v.id === 'string' && typeof v.title === 'string' && v.secs > 0
  return {
    topics: (Array.isArray(topics) ? topics : []).filter(t => isObject(t) && typeof t.id === 'string' && typeof t.name === 'string'),
    feeds: Object.fromEntries(Object.entries(isObject(feeds) ? feeds : {})
      .filter(([, feed]) => Array.isArray(feed?.videos))
      .map(([id, feed]) => [id, { at: feed.at, videos: feed.videos.filter(isVideo) }])),
  }
}

const api = {
  demo: DEMO,

  /** The last feed this browser saw, or null. Read without waiting, so the first paint is instant. */
  cached() {
    const cache = DEMO ? null : store.get('cache', isObject, null)
    const data = cache && clean(cache)
    return data?.topics.length ? data : null
  },
  keep(topics, feeds) { if (!DEMO) store.set('cache', { topics, feeds }) },

  /** The feed that ships with the app. */
  async saved() {
    return clean(window.DEEPCUT_DATA ?? await (await fetch('saved-feed.json')).json())
  },

  /** Everything the page needs from the server in one go. */
  async load() {
    const [state, feed, rated] = await Promise.all([call('GET', '/state'), call('GET', '/feed'), call('GET', '/ratings')])
    return { ...clean({ topics: state.topics, feeds: feed.feeds }), job: state.job, ratings: isObject(rated.ratings) ? rated.ratings : {} }
  },
  async feeds() { return clean(await call('GET', '/feed')).feeds },
  async refresh(topics) { return (await call('POST', '/refresh', { topics })).job },
  async job() { return (await call('GET', '/job')).job },
  async addTopic(name) { return (await call('POST', '/topics', { name })).topic },
  deleteTopic(id) { return call('DELETE', '/topics/' + encodeURIComponent(id)) },
  rate(rating) { return call('POST', '/rate', rating) },
}
