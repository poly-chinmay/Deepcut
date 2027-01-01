// Find: searches everything Deepcut has collected, also videos that are not in the feed.

const MOST_FOUND = 40      // the server sends no more than this

screens.find = {
  draw() {
    $('title').textContent = 'Find'
    const results = h('div', { id: 'results' }), about = h('p', { id: 'found', role: 'status' })
    const input = h('input', { id: 'query', type: 'search', autocomplete: 'off', maxlength: 100, placeholder: 'A word, a name or a channel', value: place.get().query ?? '' })
    let timer, turn = 0
    const run = async () => {
      clearTimeout(timer)
      const text = input.value.trim(), mine = ++turn
      place.update({ query: text })
      if (!text && state.live === false) return results.replaceChildren(problem(Object.assign(new Error(), { offline: true }), run))
      if (!text) {
        about.textContent = ''
        return results.replaceChildren(emptyState('Search the whole library.', `Deepcut looks through the titles, channels and descriptions of ${state.counts?.videos ? count(state.counts.videos, 'video') : 'every video it has'}, not only your feed.`))
      }
      if (!results.querySelector('.grid')) results.replaceChildren(loading('Searching.'))
      try {
        const videos = list((await api.find(text)).videos, isVideo)
        if (mine !== turn) return
        about.textContent = !videos.length ? '' : videos.length < MOST_FOUND ? `${count(videos.length, 'video')} for “${text}”` : `The ${MOST_FOUND} best matches for “${text}”`
        results.replaceChildren(videos.length ? h('ul', { class: 'grid' }, videos.map(v => card(v)))
          : emptyState(`Nothing for “${text}”.`, 'Try fewer or other words. To collect videos on it, add it as a topic.', 'Go to Topics', () => show('topics')))
      } catch (error) {
        if (mine !== turn) return
        about.textContent = ''
        results.replaceChildren(problem(error, run))
      }
    }
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 250) })
    $('view').replaceChildren(field('Search all videos', 'Find', run, input, { role: 'search' }), about, results)
    run()
  },
}
