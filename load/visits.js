// What people do in Deepcut, for k6. load/run.py starts it with RATE visits a second for SECONDS.
// A visit: open the app, look at the feed, search or ask for something, open a video, rate and save it. About 8 requests.
import http from 'k6/http'
import { check, sleep } from 'k6'
import { Counter } from 'k6/metrics'

const { BASE, PEOPLE, RATE = '1', SECONDS = '20' } = __ENV
const people = JSON.parse(open(PEOPLE))
const WORDS = ['history', 'chess', 'how to', 'space', 'kitchen', 'engine', 'music', 'ocean', 'city', 'bread']
const ROUTES = ['state', 'feed', 'find', 'ask', 'taste', 'shown', 'started', 'rate', 'save']
const busy = new Counter('told_to_wait'), broken = new Counter('broken')

export const options = {
  scenarios: { visits: { executor: 'constant-arrival-rate', rate: Math.round(RATE * 60), timeUnit: '1m', duration: SECONDS + 's', preAllocatedVUs: 50, maxVUs: 1000, gracefulStop: '20s' } },
  // A threshold that always holds makes k6 report each route by itself.
  thresholds: Object.fromEntries(ROUTES.flatMap(r => [[`http_req_duration{route:${r},expected_response:true}`, ['max>=0']], [`http_reqs{route:${r}}`, ['count>=0']]])),
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max', 'count'],
  insecureSkipTLSVerify: true,      // the certificate is made for this test
}

const pick = list => list[Math.floor(Math.random() * list.length)]
const think = (from, to) => sleep(from + Math.random() * (to - from))

export default function () {
  const me = pick(people)
  const headers = { Cookie: me.cookie, 'X-Feed': '1', 'Content-Type': 'application/json' }
  const call = (route, method, path, body) => {
    const r = http.request(method, `${BASE}/api/${path}`, body ? JSON.stringify(body) : null, { headers, tags: { route }, timeout: '15s' })
    // 429 and 503 with Retry-After are what an overloaded server should say. Anything else that isn't 2xx is a fault.
    const wait = (r.status === 429 || r.status === 503) && r.headers['Retry-After']
    if (wait) busy.add(1)
    else if (r.status < 200 || r.status > 299) { broken.add(1); console.error(`${route} answered ${r.status} ${r.error}`) }
    return r.status === 200 && method === 'GET' ? r.json() : null
  }

  call('state', 'GET', 'state')
  const feed = call('feed', 'GET', 'feed?topics=' + me.topics.join())
  if (!feed) return                  // the app shows what it has and comes back later
  check(feed, { 'the feed has videos': f => me.topics.some(t => f.feeds[t].length) })
  const videos = me.topics.flatMap(t => feed.feeds[t])
  think(1, 3)
  call('shown', 'POST', 'shown', { ids: videos.slice(0, 12).map(v => v.id), at: Date.now() / 1000 })
  if (Math.random() < .5) call('find', 'GET', 'find?q=' + encodeURIComponent(pick(WORDS)))
  if (Math.random() < .2) call('ask', 'GET', `ask?topics=${me.topics.slice(0, 2).join()}&words=${encodeURIComponent(pick(WORDS))}&min=600&max=2400`)
  if (Math.random() < .1) call('taste', 'GET', 'taste')
  think(1, 3)
  const video = pick(videos)
  call('started', 'POST', 'started', { id: video.id, on: true })
  call('rate', 'POST', 'rate', { id: video.id, good: Math.random() < .7, topic: me.topics[0] })
  if (Math.random() < .3) call('save', 'POST', 'save', { id: video.id, on: true })
}
