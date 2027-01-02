// The server's API, one method per call. api-demo.js has the same methods without a server.

const isLocalPage = /^https?:$/.test(location.protocol)       // served by a Deepcut server, this computer's or a hosted one
const SERVER = isLocalPage ? location.origin : 'http://127.0.0.1:8787'

/**
 * Errors carry offline: true when no server answered, otherwise a sentence for the user.
 * A hosted server that has too much to do answers 429 or 503 and says how long to wait. A short wait happens here, twice at most.
 * After that the error carries wait, in seconds.
 */
async function call(method, path, body, tries = 2) {
  let response, data
  try {
    response = await fetch(SERVER + '/api/' + path, {
      method,
      headers: method === 'GET' ? {} : { 'X-Feed': '1', 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
      keepalive: method !== 'GET',      // opening a video leaves the page while this is on its way
      signal: AbortSignal.timeout(15000),
    })
    data = await response.json()
  } catch {
    throw Object.assign(new Error('The Deepcut server is not answering.'), { offline: true })
  }
  const wait = [429, 503].includes(response.status) && Number(response.headers.get('Retry-After'))
  if (wait && tries && wait <= 5) {
    await new Promise(done => setTimeout(done, wait * 1000 * (1 + Math.random() / 2)))      // not everyone at the same moment
    return call(method, path, body, tries - 1)
  }
  if (!response.ok) throw Object.assign(new Error(data?.error || 'The Deepcut server could not do that.'), { status: response.status, data, ...(wait && { wait }) })
  return data
}

const httpApi = {
  demo: false,
  state: () => call('GET', 'state'),
  feed: topics => call('GET', 'feed?topics=' + topics.map(encodeURIComponent).join()),
  find: text => call('GET', 'find?q=' + encodeURIComponent(text)),
  ask: question => call('GET', 'ask?' + new URLSearchParams(question)),      // {topics, words, min, max}; the lengths can be left out
  taste: () => call('GET', 'taste'),
  rate: (id, good, topic) => call('POST', 'rate', { id, good, topic }),
  save: (id, on) => call('POST', 'save', { id, on }),
  started: (id, on) => call('POST', 'started', { id, on }),
  shown: (ids, at) => call('POST', 'shown', { ids, at }),
  tonight: (night, picks) => call('POST', 'tonight', { night, picks }),
  watched: (id, on) => call('POST', 'watched', { id, on }),
  pathVideos: topic => call('GET', 'path?topic=' + encodeURIComponent(topic)),
  path: (topic, path) => call('POST', 'path', { topic, path }),
  channel: (id, rule) => call('POST', 'channel', { id, rule }),
  settings: changes => call('POST', 'settings', changes),
  addTopic: name => call('POST', 'topics', { name }),
  deleteTopic: id => call('DELETE', 'topics/' + encodeURIComponent(id)),
  collect: topics => call('POST', 'collect', { topics }),
  exportLink: async () => SERVER + '/api/export',
  startTest: topic => call('POST', 'tastetest', { topic }),
  finishTest: (id, answers) => call('POST', 'tastetest/' + encodeURIComponent(id), { answers }),
  tests: () => call('GET', 'tastetest'),
}
