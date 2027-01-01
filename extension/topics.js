// The topic picker: the first screen for a new user, and the Topics screen later.

/** Topics by field, in the server's order, with the user's own topics first. */
function groups() {
  const byGroup = new Map()
  for (const topic of [...state.topics].sort((a, b) => Boolean(b.custom) - Boolean(a.custom))) {
    const name = topic.custom ? 'Your own' : topic.group || 'Other'
    byGroup.set(name, [...(byGroup.get(name) ?? []), topic])
  }
  return byGroup
}

function drawPicker() {
  // Drawing again replaces the buttons, so give focus back to the same one.
  const focused = document.activeElement?.dataset.key
  const sections = [...groups()].map(([name, topics]) => h('section', { class: 'group' },
    h('h2', {}, name), h('ul', {}, ...topics.map(topicItem))))
  $('view').replaceChildren(h('div', { class: 'groups' }, ...sections))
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
  } }, topic.name)
  const item = h('li', {}, pick)
  if (topic.custom && state.live) item.append(h('button', { type: 'button', class: 'plain', 'data-key': 'delete-' + topic.id,
    'aria-label': 'Delete ' + topic.name, onclick: () => askDelete(item, topic) }, 'Delete'))
  return item
}

/** Deleting also drops the topic's videos on the server, so ask first, in place. */
function askDelete(item, topic) {
  const keep = h('button', { type: 'button', 'data-key': 'delete-' + topic.id, onclick: drawPicker }, 'Keep')
  const remove = h('button', { type: 'button', class: 'solid', onclick: () => deleteTopic(topic) }, 'Delete')
  item.replaceChildren(h('div', { class: 'ask', role: 'group', 'aria-label': 'Delete ' + topic.name },
    h('p', {}, `Delete ${topic.name} and its videos?`), remove, keep))
  keep.focus()
}

async function deleteTopic(topic) {
  try {
    await api.deleteTopic(topic.id)
  } catch (error) { return failed(error) }
  state.topics = state.topics.filter(t => t.id !== topic.id)
  delete state.feeds[topic.id]
  setPicks(state.picks.filter(id => id !== topic.id))
  api.keep(state.topics, state.feeds)
  say(`Deleted ${topic.name}.`)
  if (state.view !== 'topics') return
  drawPicker()
  $('name').focus()
}

async function addTopic(name) {
  let topic
  try {
    topic = await api.addTopic(name)
  } catch (error) { return failed(error) }
  $('name').value = ''
  state.topics.push(topic)
  setPicks([...state.picks, topic.id])
  if (state.view === 'topics') drawPicker()
  if (state.job?.state === 'running') say(`Added ${topic.name}. Press Get new videos when this update is done.`)
  else refresh([topic.id], `Added ${topic.name}. Getting its videos.`)
}

/** The button that leads from the picker to the feed. */
function drawDone() {
  const n = state.picks.length
  $('done').disabled = !n
  $('done').textContent = n ? `Show my feed (${n} ${n === 1 ? 'topic' : 'topics'})` : 'Pick at least one topic'
}
