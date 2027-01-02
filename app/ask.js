// Ask: say how long you have and what you are in the mood for, and get three videos. mood.js reads the request and chooses.

const IDEAS = ['45 minutes, funny, while I eat', 'Half an hour, something calm before bed', 'Teach me something, I have an hour', 'A short story about Rome']

screens.ask = {
  name: 'Ask',
  draw() {
    $('title').textContent = 'What are you in the mood for?'
    const answer = h('div', { id: 'answer' }), heard = h('p', { class: 'heard', role: 'status' })
    const input = h('input', { id: 'request', type: 'text', autocomplete: 'off', maxlength: 200, enterkeyhint: 'go', placeholder: IDEAS[0], value: place.get().request ?? '' })
    let turn = 0

    /** more: three others for the same request. */
    const run = async ({ more = false } = {}) => {
      const request = input.value.trim(), mine = ++turn, before = place.get().answer
      if (!request) { place.update({ request: '', answer: undefined }); return empty() }
      const skip = more ? before?.offered ?? [] : []
      if (!more) { heard.textContent = ''; paint(); answer.replaceChildren(heard, loading('Looking through the library.')) }
      try {
        const found = await answerTo(request, { ask: api.ask, topics: state.topics, picks: state.settings.picks, skip })
        if (mine !== turn) return
        if (more && !found.picks.length) return say('That was everything that fits. Change a word or the length to get others.')
        // Kept with the page, so Back from a video shows the same three.
        const next = { heard: readBack(found.wish), missing: found.missing, withKids: found.wish.withKids, picks: found.picks, offered: [...skip, ...found.picks.map(v => v.id)] }
        place.update({ request, answer: next })
        showAnswer(next)
        if (more) answer.querySelector('h2 a')?.focus({ preventScroll: true })
      } catch (error) {
        if (mine === turn) answer.replaceChildren(problem(error, () => run({ more })))
      }
    }
    const paint = first => { document.body.className = first ? `band ink-${inkOf(first.topic)}` : floor() }
    const empty = () => { paint(); heard.textContent = ''; answer.replaceChildren() }

    const showAnswer = ({ heard: parts, missing, withKids, picks }) => {
      paint(picks[0])
      const nothing = missing && `Deepcut has nothing on “${missing}” yet`
      if (!picks.length) {
        heard.textContent = ''
        return answer.replaceChildren(heard, !parts.length && !missing ? emptyState('Say a little more.', 'A length, a mood or a subject is enough, like “20 minutes, relaxing” or “something about Rome”.')
          : missing ? emptyState(`${nothing}.`, 'To collect videos on it, add it as a topic.', 'Go to Topics', () => show('topics'))
          : emptyState('Nothing fits that.', 'Try another length, or leave something out.'))
      }
      heard.textContent = (nothing ? `${nothing}, so these go by the rest: ` : 'You asked for: ') + listWords(parts) + '.'
        + (picks.length < 3 ? ` Only ${count(picks.length, 'video')} ${picks.length === 1 ? 'fits' : 'fit'}.` : '') + (withKids ? ' Deepcut can’t tell what is right for children, so look before you press play.' : '')
      answer.replaceChildren(heard, h('ul', { class: 'grid three' }, picks.map(v => card(v))), picks.length < 3 ? '' : button('Show three others', () => run({ more: true })))
      watchLanding(answer)
    }

    const ask = h('div', { class: 'mood' }, field('What are you in the mood for?', 'Ask', () => run(), input, { role: 'search' }),
      h('div', { class: 'ideas', role: 'group', 'aria-label': 'Examples' }, IDEAS.map(idea => button(idea, () => { input.value = idea; run() }))))
    $('view').replaceChildren(ask, answer)
    const { request, answer: last } = place.get()
    // What was hidden since then stays away.
    const isHidden = v => state.actions.ratings[v.id] === false || ruleOf(v) === 'block'
    if (last) showAnswer({ ...last, picks: last.picks.filter(v => !isHidden(v)) })
    else if (request) run()
  },
}
