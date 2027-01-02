// The feed and the saved list.

const screens = {}         // name: {draw(): build the screen, update(): new data arrived, ready(): may draw without the server}
const PAGE = 24            // cards shown at first and added by Show more

const offered = new Set()

function makeDeck() {
  const { ratings, channels } = state.actions, back = place.get().opened?.id
  const done = new Set([...state.actions.watched, ...state.actions.started.map(v => v.id)])
  return mix(state.feeds, lane(), v => ratings[v.id] !== false && LENGTHS[state.settings.length].test(v.secs)
    && channels[v.channel_id]?.rule !== 'block' && (!done.has(v.id) || v.id === back))     // the one just opened stays in its place
}

screens.feed = {
  draw() {
    state.deck = makeDeck()
    state.touched = false
    state.shown = Math.min(Math.max(PAGE, place.get().shown ?? 0), state.deck.length)
    const section = sectionOf(state.view)
    $('title').textContent = section?.name ?? (shortList(names(state.settings.picks)) || 'Your feed')
    const top = section ? [h('p', { class: 'intro about-section' }, section.about)] : [...(api.demo ? [introduction()] : store.get('welcome', x => x === true, false) ? [welcome()] : wantsTests() ? [invitation()] : []), shelf()]
    watching.disconnect()
    document.body.className = floor()
    if (!state.deck.length) return $('view').replaceChildren(...top, whyEmpty())
    const [lead, ...rest] = state.deck.slice(0, state.shown).map((v, i) => noticed(card(v, { large: i === 0 })))
    document.body.className = `band ink-${inkOf(state.deck[0].topic)}`
    const first = h('ul', { class: 'grid lead' }, lead)
    $('view').replaceChildren(...(section ? [...top, first] : [first, ...top]), h('p', { id: 'missing' }),
      h('ul', { class: 'grid rest' }, rest), h('div', { id: 'end' }))
    drawMissing()
    drawEnd()
    comeAlive()
    openUp()
  },
  /** Newer videos go on screen at once only if the user has not started with the cards. Otherwise they are offered. */
  update() {
    if (!state.deck.length) return this.draw()
    drawMissing()
    wantsTests()
    const next = makeDeck(), ids = videos => videos.map(v => v.id).join()
    if (ids(next) === ids(state.deck)) return
    if (!state.touched && scrollY < 40 && !$('view').contains(document.activeElement)) return this.draw()
    const known = new Set(state.deck.map(v => v.id))
    const fresh = next.slice(0, PAGE).filter(v => !known.has(v.id)).map(v => v.id)
    if (fresh.every(id => offered.has(id))) return          // once is enough, also while the collector keeps finding more
    for (const id of fresh) offered.add(id)
    say(`${count(fresh.length, 'more video')} ${sectionOf(state.view) ? 'here' : 'for your feed'}.`, { stay: true, actions: [['Show', () => { place.update({ shown: 0 }); show(state.view) }]] })
  },
}

/** A line about picked topics that have nothing to show yet. */
function drawMissing() {
  const words = shortList(names(lane().filter(id => !state.feeds[id]?.length)))
  if (!$('missing')) return
  $('missing').hidden = !words
  $('missing').textContent = words && (state.live ? `Nothing to show for ${words} yet. ${comingWords()}` : `Videos for ${words} come when the server is on.`)
}

/** What comes after the last card: more videos, or a way on when every card is hidden. */
function drawEnd() {
  const end = $('end')
  if (!end) return
  if (state.shown < state.deck.length) return end.replaceChildren(button('Show more', () => {
    const fresh = state.deck.slice(state.shown, state.shown + PAGE).map(v => noticed(card(v)))
    state.shown += fresh.length
    place.update({ shown: state.shown })
    document.querySelector('.rest').append(...fresh)
    watchRecords()
    drawEnd()
    fresh[0].querySelector('h2 a').focus({ preventScroll: true })
  }))
  if (document.querySelector('.grid article')) return end.replaceChildren()
  end.replaceChildren(makeDeck().length ? button('Show more', () => show(state.view)) : whyEmpty())
}

function whyEmpty() {
  const { length } = state.settings, picks = lane(), section = sectionOf(state.view)
  const toTopics = ['Pick topics', () => show('topics')]
  if (!picks.length) return emptyState('No topics picked.', 'Pick at least one to fill your feed.', ...toTopics)
  if (state.feedKey !== feedKey() && state.live !== false) return loading('Ranking your videos.')
  if (length !== 'any' && picks.some(id => state.feeds[id]?.some(v => state.actions.ratings[v.id] !== false && !isWatched(v.id) && !isStarted(v.id))))
    return emptyState(`Nothing ${LENGTHS[length].words}.`, 'Your topics have videos of other lengths.', 'Show any length', () => setLength('any'))
  const isNew = !picks.some(id => state.feeds[id]?.length)
  if (!state.live) return emptyState('Nothing to show without the server.', 'This browser has no saved feed for these topics yet.')
  if (isNew && !picks.some(id => topicOf(id)?.count)) return emptyState(state.collector?.by_itself ? 'Nothing fits your topics yet.' : 'Your first videos are on their way.', comingWords(), ...(section ? [] : ['Pick more topics', () => show('topics')]))
  if (section) return emptyState('You have been through everything here.', api.demo ? 'This demo only has saved videos.' : 'Deepcut keeps looking for new videos.')
  return emptyState('You have been through everything here.', api.demo ? 'Pick more topics to see more saved videos.' : 'Deepcut keeps looking for new videos. More topics also help.', ...toTopics)
}

// What the feed has shown. Each later day a video comes a little lower, so the top makes room for others.

const shownToday = { day: '', ids: new Set(), unsent: new Set(), timer: 0 }
const watching = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) {
    clearTimeout(target.timer)
    if (isIntersecting) target.timer = setTimeout(() => { if (!document.hidden && target.isConnected) wasShown(target.video.id) }, 1000)
  }
}, { threshold: .5 })
const noticed = item => { watching.observe(item); return item }

function wasShown(id) {
  const day = new Date().toDateString()
  if (shownToday.day !== day) Object.assign(shownToday, { day, ids: new Set() })
  if (shownToday.ids.has(id)) return
  shownToday.ids.add(id)
  shownToday.unsent.add(id)
  clearTimeout(shownToday.timer)
  shownToday.timer = setTimeout(sendShown, 3000)
}

/** old: nobody asked for this, so a refusal is not worth a message. */
function sendShown() {
  if (!shownToday.unsent.size) return
  keep('shown', [[...shownToday.unsent], Math.floor(Date.now() / 1000)], { old: true })
  shownToday.unsent.clear()
  if (state.live) send().catch(failed)
}
document.addEventListener('visibilitychange', () => { if (document.hidden) sendShown() })

// Above the cards

const SHELF = 2

/** Videos that were opened and not finished. The one still being asked about stays in its place in the feed. */
function shelf(all = false) {
  const videos = state.actions.started.filter(v => v.id !== place.get().opened?.id && state.actions.ratings[v.id] !== false)
  const box = h('section', { class: 'shelf', 'aria-labelledby': 'shelf-title', hidden: !videos.length })
  const again = (isAll = all) => { const next = shelf(isAll); box.replaceWith(next); (next.hidden ? $('title') : next.querySelector('h3 a')).focus({ preventScroll: true }) }
  const act = (label, video, run) => button(label, () => { run(); again() }, { 'aria-label': `${label}: ${video.title}` })
  box.append(h('h2', { id: 'shelf-title' }, 'Continue watching'),
    h('ul', {}, videos.slice(0, all ? undefined : SHELF).map(v => h('li', {}, tile(v), h('div', {},
      h('h3', {}, h('a', { ...linkTo(v), dir: 'auto' }, v.title)),
      h('p', { class: 'meta' }, h('bdi', {}, v.channel)),
      h('div', { class: 'acts' },
        act('Finished', v, () => { change('watched', [v.id, true]); askTaste(v) }),
        act('Remove', v, () => { change('started', [v.id, false]); say('Removed. It can show up in your feed again.', { actions: [['Undo', () => { change('started', [v.id, true], { video: v }); draw() }]] }) })))))),
    !all && videos.length > SHELF ? button(`Show all ${videos.length}`, () => again(true)) : '')
  return box
}

/** The demo opens on a full feed, so it says once what this is. */
function introduction() {
  const box = h('section', { class: 'hello', hidden: store.get('introduced', x => x === true, false) })
  const close = () => { store.set('introduced', true); box.hidden = true }
  box.append(h('p', {}, h('b', {}, 'Long, useful videos that few people have seen.'),
    ' Deepcut ranked these in your browser just now. Press Good or Not for me on a few, and the feed learns. Press Scores to see why a video is here.'),
  h('div', { class: 'acts' }, button('Change topics', () => { close(); show('topics') }, { class: 'solid' }),
    button('Got it', () => { close(); $('title').focus({ preventScroll: true }) })))
  return box
}

/** The same for someone who has just made an account on the hosted version, above their first feed. Only this browser remembers it. */
function welcome() {
  const close = () => { store.remove('welcome'); box.remove() }
  const box = h('section', { class: 'hello', 'aria-labelledby': 'welcome' },
    h('div', {}, h('h2', { id: 'welcome' }, 'Three things to know'), h('ul', {},
      h('li', {}, 'The two thumbs, Good and Not for me, teach your feed. Scores tells you why a video is here.'),
      h('li', {}, 'Videos open on YouTube. What you did not finish waits for you here.'),
      h('li', {}, 'Tonight has one pick for this evening. Learn puts a topic in order, from the basics up.'))),
    h('div', { class: 'acts' }, button('Got it', () => { close(); $('title').focus({ preventScroll: true }) }, { class: 'solid' }), button('Change topics', () => { close(); show('topics') })))
  return box
}

const TESTS = 4, LOOKED = 3      // how many taste tests are worth asking for (docs/learning.md), and after how many ratings
const tests = { asked: false, get done() { return store.get('tests-done', Number.isInteger, TESTS) }, set done(n) { store.set('tests-done', n) } }

/** On the hosted version, someone who has looked around and hasn't said no is asked for a few taste tests.
 *  How many they did is asked once a visit and remembered, so that the box is there from the start and doesn't push the cards down later. */
function wantsTests() {
  if (!state.account || store.get('no-tests', x => x === true, false) || Object.keys(state.actions.ratings).length < LOOKED) return false
  if (!tests.asked && state.live) {
    tests.asked = true
    api.tests().then(({ overall }) => { tests.done = overall.sessions }, () => { tests.asked = false })
  }
  return tests.done < TESTS
}

function invitation() {
  const box = h('section', { class: 'hello', 'aria-labelledby': 'invitation' },
    h('div', {}, h('h2', { id: 'invitation' }, tests.done ? `${tests.done} of ${TESTS} taste tests done` : 'Whose picks do you like more?'),
      h('p', {}, tests.done ? 'Another topic shows more. ' : 'Up to 10 videos, some picked by Deepcut and some by YouTube. You say what you would watch, and then see who picked it. ', 'Your answers also teach your feed.')),
    h('div', { class: 'acts' }, button(tests.done ? 'Next taste test' : 'Take a taste test', () => show('test'), { class: 'solid' }),
      button('No thanks', () => { store.set('no-tests', true); box.remove(); $('title').focus({ preventScroll: true }) })))
  return box
}

screens.saved = {
  draw() {
    $('title').textContent = 'Saved'
    $('view').replaceChildren(state.actions.saved.length
      ? h('ul', { class: 'grid' }, state.actions.saved.map(v => card(v, { inSaved: true })))
      : emptyState('Nothing saved yet.', 'Press Save on a video and it waits for you here.', 'Go to the feed', () => show('feed')))
  },
  update() {
    const shown = [...document.querySelectorAll('.grid > li')].filter(item => item.querySelector('article')).map(item => item.video.id)
    if (shown.join() !== state.actions.saved.map(v => v.id).join() && !$('view').querySelector('.slot')) this.draw()
  },
}
