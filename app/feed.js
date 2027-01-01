// The feed and the saved list.

const screens = {}         // name: {draw(): build the screen, update(): new data arrived, ready(): may draw without the server}
const PAGE = 24            // cards shown at first and added by Show more

const offered = new Set()

function makeDeck() {
  const { ratings, channels } = state.actions, back = place.get().opened?.id
  const watched = new Set(state.actions.watched)
  return mix(state.feeds, state.settings.picks, v => ratings[v.id] !== false && LENGTHS[state.settings.length].test(v.secs)
    && channels[v.channel_id]?.rule !== 'block' && (!watched.has(v.id) || v.id === back))     // the one just opened stays in its place
}

screens.feed = {
  draw() {
    state.deck = makeDeck()
    state.touched = false
    state.shown = Math.min(Math.max(PAGE, place.get().shown ?? 0), state.deck.length)
    $('title').textContent = shortList(names(state.settings.picks)) || 'Your feed'
    if (!state.deck.length) return $('view').replaceChildren(whyEmpty())
    $('view').replaceChildren(h('p', { id: 'missing' }),
      h('ul', { class: 'grid feed' }, state.deck.slice(0, state.shown).map((v, i) => card(v, { large: i === 0 }))), h('div', { id: 'end' }))
    drawMissing()
    drawEnd()
  },
  /** Newer videos go on screen at once only if the user has not started with the cards. Otherwise they are offered. */
  update() {
    if (!state.deck.length) return this.draw()
    drawMissing()
    const next = makeDeck(), ids = videos => videos.map(v => v.id).join()
    if (ids(next) === ids(state.deck)) return
    if (!state.touched && scrollY < 40 && !$('view').contains(document.activeElement)) return this.draw()
    const known = new Set(state.deck.map(v => v.id))
    const fresh = next.slice(0, PAGE).filter(v => !known.has(v.id)).map(v => v.id)
    if (fresh.every(id => offered.has(id))) return          // once is enough, also while the collector keeps finding more
    for (const id of fresh) offered.add(id)
    say(`${count(fresh.length, 'more video')} for your feed.`, { stay: true, actions: [['Show', () => { place.update({ shown: 0 }); show('feed') }]] })
  },
}

/** A line about picked topics that have nothing to show yet. */
function drawMissing() {
  const words = shortList(names(state.settings.picks.filter(id => !state.feeds[id]?.length)))
  if (!$('missing')) return
  $('missing').hidden = !words
  $('missing').textContent = words && (state.live ? `Nothing to show for ${words} yet. ${comingWords()}` : `Videos for ${words} come when the server is on.`)
}

/** What comes after the last card: more videos, or a way on when every card is hidden. */
function drawEnd() {
  const end = $('end')
  if (!end) return
  if (state.shown < state.deck.length) return end.replaceChildren(button('Show more', () => {
    const fresh = state.deck.slice(state.shown, state.shown + PAGE).map(v => card(v))
    state.shown += fresh.length
    place.update({ shown: state.shown })
    document.querySelector('.grid').append(...fresh)
    drawEnd()
    fresh[0].querySelector('h2 a').focus({ preventScroll: true })
  }))
  if (document.querySelector('.grid article')) return end.replaceChildren()
  end.replaceChildren(makeDeck().length ? button('Show more', () => show('feed')) : whyEmpty())
}

function whyEmpty() {
  const { picks, length } = state.settings
  const toTopics = ['Pick topics', () => show('topics')]
  if (!picks.length) return emptyState('No topics picked.', 'Pick at least one to fill your feed.', ...toTopics)
  if (state.feedKey !== feedKey() && state.live !== false) return loading('Ranking your videos.')
  if (length !== 'any' && picks.some(id => state.feeds[id]?.some(v => state.actions.ratings[v.id] !== false && !isWatched(v.id))))
    return emptyState(`Nothing ${LENGTHS[length].words}.`, 'Your topics have videos of other lengths.', 'Show any length', () => setLength('any'))
  const isNew = !picks.some(id => state.feeds[id]?.length)
  if (!state.live) return emptyState('Nothing to show without the server.', 'This browser has no saved feed for these topics yet.')
  if (isNew && !picks.some(id => topicOf(id)?.count)) return emptyState('Your first videos are on their way.', comingWords(), 'Pick more topics', () => show('topics'))
  return emptyState('You have been through everything here.', api.demo ? 'Pick more topics to see more saved videos.' : 'Deepcut keeps looking for new videos. More topics also help.', ...toTopics)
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
