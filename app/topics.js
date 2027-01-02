// The topic picker: the first screen for a new user, and the Topics screen later.

/** Why a topic has no videos yet, in one honest sentence. Collecting is slow on purpose. */
function comingWords() {
  const c = state.collector
  if (!state.live) return 'This goes on when the server is on.'
  if (api.demo) return 'This demo only has saved videos.'
  if (c?.state === 'resting') return `YouTube asked for a break, so Deepcut goes on at ${when(c.resting_until)}.`
  if (c?.state === 'offline') return 'Deepcut goes on when the internet is back.'
  if (isOff(c)) return c.message
  if (c?.by_itself) return 'New videos come in every day, and one that fits shows up here by itself.'
  if (c?.searches_left === 0) return 'Today’s searches are used up, so this goes on tomorrow.'
  return 'Deepcut reads a few pages a minute, so the first videos can take some minutes.'
}

/** What adding a topic does for something that isn't in the library. */
const addHint = () => state.collector?.by_itself ? 'New videos come in every day. Add it as a topic, and one that fits shows up in your feed.' : 'To collect videos on it, add it as a topic.'

screens.topics = {
  draw() {
    const isFirst = !state.settings.onboarded
    $('title').textContent = isFirst ? 'What do you want to go deep on?' : 'Topics'
    const input = h('input', { id: 'name', autocomplete: 'off', maxlength: 60, placeholder: 'For example, compiler design' })
    $('view').replaceChildren(
      isFirst && h('p', { class: 'intro' }, state.account ? 'Welcome to Deepcut. ' : '', 'Pick a few topics. Deepcut fills this page with small, lasting videos on them, and says why each one is there. The number is how many videos it already has.') || '',
      field('Add your own topic', 'Add topic', () => addTopic(input), input, { id: 'add' }), h('div', { class: 'groups', id: 'groups' }))
    this.update(true)
  },
  update(always) {
    // Drawing again replaces the buttons, so give focus back to the same one.
    const focused = document.activeElement?.dataset.key
    if ($('groups').querySelector('.ask')) return          // a question is open
    drawDone()
    // Replacing a button while it is being pressed would lose the click, so nothing is drawn again without a reason.
    const now = JSON.stringify([state.topics, state.settings.picks, state.live, comingWords()])
    if (now === this.drawn && !always) return
    this.drawn = now
    $('add').hidden = !state.live
    $('groups').replaceChildren(...[...groups(state.topics)].map(([name, topics]) => h('section', { class: 'group' }, h('h2', {}, name), h('ul', {}, topics.map(topicItem)))))
    if (!state.topics.length) $('groups').replaceChildren(state.live === false ? emptyState(...isHosted() ? ['Deepcut can’t be reached.', 'Your topics appear here by themselves when it can.'] : ['Deepcut is not running yet.', 'Start the server as shown above. Your topics appear here by themselves.']) : loading('Getting the topics.'))
    if (focused) document.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true })
  },
}

/** Topics by field, in the server's order, with the user's own topics first. */
function groups(topics) {
  const byGroup = new Map()
  for (const topic of [...topics].sort((a, b) => Boolean(b.custom) - Boolean(a.custom))) {
    const name = topic.custom ? 'Your own' : topic.section ? 'Easy watching' : topic.group || 'Other'
    byGroup.set(name, [...(byGroup.get(name) ?? []), topic])
  }
  return byGroup
}

function topicItem(topic) {
  const isPicked = () => state.settings.picks.includes(topic.id)
  const pick = button('', () => {
    const from = middle(pick)
    changeScreen(() => {
      setPicks(isPicked() ? without(state.settings.picks, topic.id) : [...state.settings.picks, topic.id])
      document.body.className = floor()
      screens.topics.update()
    }, from)
    paintBar()
  }, { class: `pick ink-${inkOf(topic.id)}`, 'data-key': 'pick-' + topic.id, 'aria-pressed': isPicked() })
  pick.append(topic.name, ' ', h('small', {}, topic.count ? topic.count.toLocaleString('en') : 'none yet'), h('span', { class: 'sr' }, topic.count ? ' videos' : ''))
  const item = h('li', {}, pick)
  if (topic.custom && state.live) item.append(button('Delete', () => askDelete(item, topic), { class: 'plain', 'data-key': 'delete-' + topic.id, 'aria-label': 'Delete ' + topic.name }))
  if (!topic.count && isPicked()) item.append(h('p', { class: 'wait' }, comingWords()))
  return item
}

/** Deleting also drops the topic's videos on the server, so ask first, in place. */
function askDelete(item, topic) {
  const close = () => { item.replaceChildren(); screens.topics.update(true); document.querySelector(`[data-key="delete-${CSS.escape(topic.id)}"]`)?.focus() }
  const keep = button('Keep', close)
  const remove = button('Delete', async () => {
    remove.disabled = true
    try { await api.deleteTopic(topic.id) } catch (error) { failed(error, true); return close() }
    state.topics = without(state.topics, topic.id)
    delete state.feeds[topic.id]
    setPicks(without(state.settings.picks, topic.id))
    say(`Deleted ${topic.name}.`)
    if (state.view !== 'topics') return
    item.replaceChildren()
    screens.topics.update(true)
    $('name').focus()
  }, { class: 'solid' })
  item.replaceChildren(h('div', { class: 'ask', role: 'group', 'aria-label': 'Delete ' + topic.name }, h('p', {}, `Delete ${topic.name} and its videos?`), remove, keep))
  keep.focus()
}

let adding = false
async function addTopic(input) {
  const name = input.value.trim()
  if (name.length < 2) { say('Type a topic name of at least 2 letters.'); return input.focus() }
  if (adding) return                  // a second Enter would only bring "You already have that topic"
  adding = true
  try {
    const { topic } = await api.addTopic(name)
    input.value = ''
    state.topics.push({ count: 0, at: null, ...topic })
    setPicks([...state.settings.picks, topic.id])
    say(`Added ${topic.name}.`)                          // the topic itself says when its videos come
    if (state.view === 'topics') screens.topics.update()
    connect()
  } catch (error) { failed(error, true) } finally { adding = false }
}

const setPicks = picks => change('settings', [{ picks }])

/** The button that leads from the picker to the feed. */
function drawDone() {
  const n = state.settings.picks.length
  $('done').disabled = !n
  $('done').textContent = n ? `Show my feed (${count(n, 'topic')})` : 'Pick at least one topic'
}
