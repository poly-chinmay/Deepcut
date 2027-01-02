// The order of a learning path, without a browser: node tests/path.test.js
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const root = path.join(__dirname, '..'), read = file => fs.readFileSync(path.join(root, file), 'utf8')
const app = vm.createContext({})
vm.runInContext(read('app/path-steps.js') + read('app/path.js') + '; Object.assign(this, { PATH_STEPS, missingSteps })', app)
const plain = value => JSON.parse(JSON.stringify(value))
let n = 0
const video = (title, more) => ({ id: 'v' + ++n, title, channel: 'C' + n, secs: 1800, score: .8, parts: { depth: .5 }, ...more })
const titles = p => plain(p.steps.map(s => [s.name, s.videos.map(v => v.title)]))

// Every built-in topic has steps, and only those.
const topics = JSON.parse(read('server/topics.json')).filter(t => !t.section).map(t => t.id)
assert.deepEqual(Object.keys(app.PATH_STEPS).sort(), topics.sort())
for (const [id, steps] of Object.entries(app.PATH_STEPS)) {
  assert.equal(new Set(steps.map(s => s[0])).size, steps.length, id)
  for (const step of steps) assert.ok(step.length === 3 && step.every(x => typeof x === 'string' && x), `${id}: ${step[0]}`)
}

// From the basics to advanced, whatever the order they came in.
const rag = [video('Building Production-Ready RAG'), video('HNSW for Vector Search'), video('Hybrid Search with BM25'), video('What is a Vector Database?'), video('RAG Explained For Beginners'), video('Cooking rice')]
const first = app.buildPath('retrieval-and-rag', rag)
assert.deepEqual(titles(first), [['The idea', ['RAG Explained For Beginners']], ['Embeddings and vector search', ['What is a Vector Database?']], ['Inside the index', ['HNSW for Vector Search']],
  ['Better results', ['Hybrid Search with BM25']], ['RAG in real use', ['Building Production-Ready RAG']]])
assert.deepEqual(plain(app.missingSteps('retrieval-and-rag', first)), ['Late interaction'])

// What was watched stays, better ones take the other places, and a swapped video does not come back.
const better = video('Hybrid Search and Reranking', { score: 1.5 }), third = video('BM25 in practice', { score: .9 }), [hybrid] = first.steps[3].videos
const renewed = app.buildPath('retrieval-and-rag', [...rag, better, third], { old: first, isKept: v => v === hybrid })
assert.deepEqual(new Set(titles(renewed)[3][1]), new Set([hybrid.title, better.title]))
const swapped = app.swapVideo('retrieval-and-rag', renewed, better.id, [...rag, better, third])
assert.ok(titles(swapped)[3][1].includes(third.title))
assert.deepEqual(plain(swapped.out), [better.id])
assert.equal(app.swapVideo('retrieval-and-rag', swapped, third.id, [...rag, better, third]), null)
assert.ok(!titles(app.buildPath('retrieval-and-rag', [...rag, better], { old: swapped })).flat(2).includes(better.title))

// Parts of a series stay in their own order, and a topic of one's own has general steps.
const own = app.buildPath('custom-1', [video('Advanced knots'), video('Knots part 3', { channel: 'K' }), video('Knots for beginners'), video('Knots part 2', { channel: 'K' })])
assert.deepEqual(titles(own), [['Start here', ['Knots for beginners', 'Knots part 2']], ['Go further', ['Knots part 3']], ['Go deep', ['Advanced knots']]])

// A late lecture goes by its own subject, not by the name of its course.
assert.deepEqual(titles(app.buildPath('databases', [video('#15 - Query Planning (Intro to Database Systems)'), video('Lecture 1: Intro to Database Systems')])),
  [['How a database is built', ['Lecture 1: Intro to Database Systems']], ['Running a query', ['#15 - Query Planning (Intro to Database Systems)']]])

// The reason only says what the title shows.
assert.match(app.pathReason('retrieval-and-rag', 'The idea', rag[4]), /^Sounds like an introduction, “rag explained” is in the title$/)
console.log('The learning paths are in order.')
