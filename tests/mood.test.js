// Tests of app/mood.js: node tests/mood.test.js
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8')
const context = vm.createContext({ Intl })
vm.runInContext(read('app/deck.js') + read('app/mood.js') + ';globalThis.out = { understand, questionFor, choose, answerTo, readBack, sentence, MOODS }', context)
const { understand, questionFor, choose, answerTo, readBack, sentence, MOODS } = context.out
const topics = JSON.parse(read('server/topics.json'))
const same = (a, b, text) => assert.deepEqual(JSON.parse(JSON.stringify(a)), b, text)

// What is heard: [request, what the page says back]
for (const [request, heard] of [
  ['45 minutes, funny, while I eat', ['about 45 minutes', 'funny', 'good while you eat']],
  ['Half an hour, something calm before bed', ['about 30 minutes', 'calm']],
  ['Teach me something, I’ve got an hour', ['about an hour', 'to learn from']],
  ['an hour and a half', ['about 1 hour and 30 minutes']],
  ['1h30', ['about 1 hour and 30 minutes']],
  ['1 hour and 20 minutes', ['about 1 hour and 20 minutes']],
  ['1.5 hours', ['about 1 hour and 30 minutes']],
  ['forty-five minutes', ['about 45 minutes']],
  ['a 20-minute video', ['about 20 minutes']],
  ['20-30 min', ['20 to 30 minutes']],
  ['between 20 and 30 minutes', ['20 to 30 minutes']],
  ['1 to 2 hours', ['an hour to 2 hours']],
  ['under 20 minutes', ['at most 20 minutes']],
  ['20 minutes or less', ['at most 20 minutes']],
  ['at least an hour', ['at least an hour']],
  ['quick laugh', ['short', 'funny']],
  ['not too long', ['not too long']],
  ['nothing heavy', ['easy to follow']],
  ['I had a long day', ['easy to follow']],
  ['I don’t want to think', ['easy to follow']],
  ['train ride, no talking', ['calm', '“train ride”']],
  ['something easy, no comedy', ['easy to follow', 'not funny']],
  ['documentary, not about war or politics', ['a good story', 'no “war”', 'no “politics”']],
  ['databases', ['Databases']],
  ['watch repair', ['Watches and clocks', '“repair”']],
  ['what should I watch?', ['anything good']],
  ['make me laugh, nothing longer than 10 minutes', ['at most 10 minutes', 'funny']],
  ['no longer than an hour', ['at most an hour']],
  ['don’t show me comedy', ['not funny']],
  ['I have a 25 min train ride, want something interesting', ['about 25 minutes', 'surprising']],
  ['I only have 10 minutes before a meeting', ['about 10 minutes']],
  ['long flight', ['long']],
  ['lunch break, learn something new', ['good while you eat', 'to learn from']],
  ['dinner with family, 40 min', ['about 40 minutes', 'good while you eat']],
  ['watch with my kids', ['with children around', 'easy to follow']],
  ['deep dive into postgresql, no beginner stuff', ['deep', '“postgres”', 'not for beginners']],
  ['World War Two', ['“ww2”']],
  ['how do black holes work', ['“black holes”']],
  ['deep learning', ['“deep learning”']],
  ['new york pizza', ['“new york pizza”']],
  ['new videos about ai agents', ['AI agents', 'new']],
  ['something I haven’t seen', ['anything good']],
  ['Dvořák', ['“dvorak”']],
  ['', []],
]) same(readBack(understand(request, topics)), heard, request)

// Every mood has the words it needs, and only names topics that exist.
for (const [name, mood] of Object.entries(MOODS)) {
  assert.ok(mood.label && mood.not && mood.asked.global, name)
  for (const id of Object.keys(mood.topics)) assert.ok(id === '*' || topics.some(t => t.id === id), `${name}: ${id}`)
}

// What is chosen
const video = (id, title, mins, rest) => ({ id, title, channel: 'Channel ' + id, secs: mins * 60, views: 90000, score: .8, published_at: 1e9, snippet: null, ...rest })
const now = 1.1e9, pick = (request, feeds, found = [], more) => choose(understand(request, topics), { feeds, found }, { topics, now, ...more })
const ids = picks => picks.map(v => v.id)

const comedy = [video('a', 'Half a set', 20), video('b', 'A set', 44), video('c', 'Another set', 50), video('d', 'Long set', 60), video('e', 'One more', 40)]
const funny = pick('45 minutes, funny', { comedy })
same(ids(funny), ['b', 'c', 'e'])
assert.equal(sentence(funny[0].why), 'It is 44 minutes long and is from a comedy channel.')
same(ids(pick('45 minutes, funny', { comedy }, [], { skip: ids(funny) })), ['d', 'a'])
assert.match(sentence(pick('45 minutes, funny', { comedy }, [], { skip: ids(funny) })[0].why), /is longer than you asked for/)
// One channel gives one video, as long as others fit
same(ids(pick('funny, 45 min', { comedy: [video('a', 'x', 45, { channel: 'One' }), video('b', 'y', 45, { channel: 'One' }), video('c', 'z', 40), video('d', 'w', 39)] })), ['a', 'c', 'd'])
// Half a name comes last, and the card says so
const scott = pick('Tom Scott', {}, [video('a', 'Scott on film', 20), video('b', 'Bells', 20, { channel: 'Tom Scott' })])
same(ids(scott), ['b', 'a'])
assert.match(sentence(scott[1].why), /doesn’t mention “tom”/)
same(ids(pick('history, not about war', { history: [video('a', 'The war of the roses', 30), video('b', 'Roads', 30)] })), ['b'])
// A rare word counts for more than a common one
const counted = (request, found, counts) => choose(understand(request, topics), { feeds: {}, found, counts }, { topics, now })
const synth = counted('build a synth', [video('a', 'Build an agent', 30), video('b', 'A modular synth', 30), video('c', 'Build a house', 30)], { build: 400, synth: 9 })
same(ids(synth), ['b'])
assert.match(sentence(synth[0].why), /has “synth” in its title.*doesn’t mention “build”/)
// The title is quoted as it is, also when another name was asked for
assert.match(sentence(pick('ww2', {}, [video('a', 'Tanks of World War II', 30)])[0].why), /“world war ii”/)
// No stand-up with children around, also when it has to be funny
same(ids(pick('funny, with my kids', { comedy, 'while-you-eat': [video('k', 'Trains', 20)] })), ['k'])
// It does not claim what it can't know
assert.match(sentence(pick('funny history', { history: [video('a', 'Roads', 30)], comedy: [] })[0].why), /is on history.*may not be funny/)
same(ids(pick('new, about roads', {}, [video('old', 'Roads', 30), video('new', 'Roads', 30, { published_at: now - 86400 })])), ['new', 'old'])

// Lengths go to the server only when one was asked for
assert.ok(!('min' in questionFor(understand('funny', topics), topics, [])))
same(questionFor(understand('10 minutes', topics), topics, ['databases']), { topics: ['databases'], words: [], min: 216, max: 825 })

;(async () => {
  const asked = []
  const ask = async question => { asked.push(question); return { feeds: question.topics.includes('comedy') ? { comedy } : {}, found: [] } }
  const answer = await answerTo('zebras, funny', { ask, topics, picks: [] })
  same([answer.missing, answer.picks.length, asked.length], ['zebras', 3, 2])
  same([(await answerTo('zebras', { ask, topics, picks: [] })).picks.length, asked.length], [0, 3])
  same((await answerTo('hello there', { ask, topics, picks: [] })).picks, [])
  assert.equal(asked.length, 3, 'nothing was asked, so nothing is looked up')
  const football = await answerTo('football history', { topics, picks: [], ask: async () => ({ feeds: { history: [video('a', 'Roads', 30)] }, found: [], counts: { football: 0 } }) })
  same([football.missing, ids(football.picks)], ['football', ['a']])
  console.log('The requests are read and answered as they should be.')
})().catch(error => { console.error(error); process.exitCode = 1 })
