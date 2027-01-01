// The topic picker: the first screen for a new user, and the Topics screen later.

const hasVideos = topic => Boolean(state.feeds[topic.id]?.videos.length)

/** Topics by field, in the server's order, with the user's own topics first. */
function groups(topics) {
  const byGroup = new Map()
  for (const topic of [...topics].sort((a, b) => Boolean(b.custom) - Boolean(a.custom))) {
    const name = topic.custom ? 'Your own' : topic.group || 'Other'
    byGroup.set(name, [...(byGroup.get(name) ?? []), topic])
  }
  return byGroup
}

function drawPicker() {
  // Drawing again replaces the buttons, so give focus back to the same one.
  const focused = document.activeElement?.dataset.key
  // Without the server a topic with no videos is a dead end, so it is left out. A picked one stays, to be unpicked.
  const offered = state.topics.filter(t => state.live || hasVideos(t) || state.picks.includes(t.id))
  const left = state.topics.length - offered.length
  const sections = [...groups(offered)].map(([name, topics]) => h('section', { class: 'group' },
    h('h2', {}, name), h('ul', {}, ...topics.map(topicItem))))
  $('view').replaceChildren(h('div', { class: 'groups' }, ...sections),
    ...(left && !api.demo ? [h('p', { class: 'left' }, `${left} more ${left === 1 ? 'topic needs' : 'topics need'} the feed server to get videos.`)] : []))
  if (!sections.length) $('view').replaceChildren(h('p', { class: 'empty' }, 'The saved topics could not be loaded. Start the feed server to get them.'))
  if (focused) document.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true })
  drawDone()
}

function topicItem(topic) {
  const pick = h('button', { type: 'button', class: 'pick', 'data-key': 'pick-' + topic.id, 'aria-pressed': state.picks.includes(topic.id), onclick: () => {
    const on = !state.picks.includes(topic.id)
    setPicks(on ? [...state.picks, topic.id] : state.picks.filter(id => id !== topic.id))
    pick.setAttribute('aria-pressed', on)
    drawDone()
  } }, topic.name, ...(state.live && !state.feeds[topic.id] ? [' ', h('small', {}, 'no videos yet')] : []))
  const item = h('li', {}, pick)
  if (topic.custom && state.live) item.append(h('button', { type: 'button', class: 'plain', 'data-key': 'delete-' + topic.id,
    'aria-label': 'Delete ' + topic.name, onclick: () => askDelete(item, topic) }, 'Delete'))
  return item
}

/** Deleting also drops the topic's videos on the server, so ask first, in place. */
function askDelete(item, topic) {
  const keep = h('button', { type: 'button', 'data-key': 'delete-' + topic.id, onclick: drawPicker }, 'Keep')
  const remove = h('button', { type: 'button', class: 'solid', onclick: () => { remove.disabled = true; deleteTopic(topic) } }, 'Delete')
  item.replaceChildren(h('div', { class: 'ask', role: 'group', 'aria-label': 'Delete ' + topic.name },
    h('p', {}, `Delete ${topic.name} and its videos?`), remove, keep))
  keep.focus()
}

async function deleteTopic(topic) {
  try {
    await api.deleteTopic(topic.id)
  } catch (error) {
    failed(error)
    if (state.view === 'topics') drawPicker()
    return
  }
  state.topics = state.topics.filter(t => t.id !== topic.id)
  delete state.feeds[topic.id]
  setPicks(state.picks.filter(id => id !== topic.id))
  api.keep(state.topics, state.feeds)
  say(`Deleted ${topic.name}.`)
  if (state.view !== 'topics') return
  drawPicker()
  $('name').focus()
}

let adding = false
async function addTopic(name) {
  if (adding) return                  // a second Enter would only bring "You already have that topic"
  adding = true
  let topic
  try {
    topic = await api.addTopic(name)
  } catch (error) { return failed(error) } finally { adding = false }
  $('name').value = ''
  state.topics.push(topic)
  setPicks([...state.picks, topic.id])
  if (state.view === 'topics') drawPicker()
  if (state.job?.state === 'running') say(`Added ${topic.name}. Its videos come after this update.`)
  else refresh([topic.id], `Added ${topic.name}. Getting its videos.`)
}

/** The button that leads from the picker to the feed. */
function drawDone() {
  const n = state.picks.length
  $('done').disabled = !n
  $('done').textContent = n ? `Show my feed (${n} ${n === 1 ? 'topic' : 'topics'})` : 'Pick at least one topic'
}
