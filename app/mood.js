// Reads a request in plain words, like "45 minutes, funny, while I eat", and chooses three videos for it.
// Pure functions. Every rule is a word list that can be read, so a pick can always say what it was picked for.

const SECTIONS = { comedy: 0, 'while-you-eat': 0, history: 0 }
const MAKING = { woodworking: 1, electronics: 1, 'bread-baking': 1, cooking: .9, 'watch-repair': .9, synthesizers: .7, 'film-making': .7, 'type-and-design': .7 }

/** asked: what people write. topics: how well each topic fits, where * is every topic that is no section.
    title: words in a title or channel name that show it fits. why: the reason on a card when its topic is what fits. Without
    one the card names the topic, because that is all that is known. */
const MOODS = {
  cheer: { label: 'to cheer you up', why: 'is there to entertain', not: 'may not be that cheerful', topics: { comedy: 1, 'while-you-eat': .6 },
    asked: /\b(cheer(ing)? (me|us) up|(feel(ing)?|im|am) (so |really |a bit |very )*(sad|down|low|lonely|upset|blue)|sad|bad day|rough (day|week|time)|heartbroken)\b/g },
  funny: { label: 'funny', why: 'is from a comedy channel', not: 'may not be funny', topics: { comedy: 1 }, title: /\b(funny|funniest|comedy|hilarious|jokes?|stand-?up|sketch|parody|humou?r)\b/,
    asked: /\b(funny|funnier|fun|laugh(s|ing|ter)?|hilarious|comedy|comedies|comedians?|jokes?|silly|humou?r(ous)?|goofy|witty|stand-? ?up|sketch(es)?)\b/g },
  eat: { label: 'good while you eat', why: 'is easy to follow while you eat', not: 'may need your full attention', topics: { 'while-you-eat': 1, comedy: .7, history: .4 },
    asked: /\b((while|when|as) (i|we|im|i am|we are|were) (eat|eating|have|having|am eating)( (my |our |some |a )?(lunch|dinner|breakfast|brunch|supper|food|meal|snack))?|(while|during|when) eating|(im|i am|were|we are) (eating|hungry|having)( alone| (lunch|dinner|breakfast))?|(?<=^ |, )(lunch|dinner|breakfast)( ?time| break)?|(with|over|during|for|at|to) (my |our |a |the )?(lunch|dinner|breakfast|brunch|supper|meal|snack)( ?time| break)?|(lunch|dinner|breakfast|meal) ?(time|break)|eating (lunch|dinner|breakfast))\b/g },
  calm: { label: 'calm', not: 'may not be that calm', topics: { 'watch-repair': .7, woodworking: .65, 'bread-baking': .65, 'while-you-eat': .5, synthesizers: .5, 'planets-and-space': .5, history: .4 },
    title: /\b(relax(ing)?|calm(ing)?|no talking|sleep|bedtime|quiet|peaceful|ambient|walk(ing)?|train|cozy|cosy|soothing|silent|restor(ing|ation))\b/,
    asked: /\b(calm(ing|er)?|relax(ed|ing)?|chill(ed|ing)?|cozy|cosy|peaceful|quiet|(to )?(fall asleep|sleep)( to)?|(before|in) bed|bed ?time|unwind|wind(ing)? down|soothing|stress(ed|ful)?|anxious|anxiety|gentle|slow|no talking)\b/g },
  easy: { label: 'easy to follow', why: 'is easy to follow', not: 'may need your full attention', topics: { 'while-you-eat': 1, comedy: .8, history: .4 },
    asked: /\b(easy|light|light ?hearted|lazy|tired|exhausted|brain ?dead|hungover|sick|mindless|background|entertain(ing|ment|ed)?|after work|(while|when) (i|we|im) (am )?(cook|clean|drive|walk|run|exercise|work out|commute|draw|knit|iron)(ing)?|(while|when) (i |im )?(do|doing) (the |my |some )?(dishes|laundry|chores|cleaning))\b/g },
  learn: { label: 'to learn from', not: 'may not teach you much', topics: { '*': 1, history: .8, 'while-you-eat': .6, comedy: .2 }, title: /\b(lecture|explained|introduction|course|lesson|tutorial)\b/,
    asked: /\b(learn|(?<!(deep|machine|reinforcement) )learning|educational|education|teach( me| us)?|smart(er)?|informative|useful|explain(s|ed|er)?|knowledge|lectures?|study(ing)?|productive)\b/g },
  deep: { label: 'deep', not: 'may not go very deep', topics: { '*': .8, history: .4 }, title: /\b(lecture|seminar|internals|deep dive|advanced|theory|proof|in depth|keynote)\b/,
    asked: /\b(deep dives?|(deep(er)?|hard|heavy)(?! (learning|sea|space|ocean|drives?|metal|work))|challeng(e|ing)( me)?|serious|focus(ed)?|concentrate|technical|in depth|dense|nerdy|hardcore|advanced|thought ?provoking|mind ?bending|makes? me think)\b/g },
  curious: { label: 'surprising', not: 'may not surprise you', topics: { 'history-of-technology': .5, 'planets-and-space': .5, evolution: .5, linguistics: .5, 'ancient-history': .5, 'while-you-eat': .5, history: .5 },
    title: /\b(weird(est)?|strange(st)?|myster(y|ies|ious)|secrets?|unsolved|unexplained|unexpected|accident(al|ally)?|impossible|bizarre|surprising(ly)?)\b/,
    asked: /\b(curious|curiosity|interesting|fascinating|surpris(e|es|ing)( me)?|weird|strange|bizarre|bored|random|mind ?blow(ing|n)|unexpected|unusual)\b/g },
  story: { label: 'a good story', not: 'may not tell a story', topics: { history: 1, 'history-of-technology': .9, 'ancient-history': .9, 'while-you-eat': .6 },
    title: /\b(story|stories|documentary|rise and fall|journey|hunt(ing)?|adventure|expedition|tale)\b/,
    asked: /\b(stor(y|ies)|documentar(y|ies)|gripping|binge|dramatic|adventures?|epic)\b/g },
  dark: { label: 'dark', not: 'may not be that dark', topics: { history: .3 }, title: /\b(horror|haunt(ed|ing)?|ghosts?|murder(s|ed|er)?|dark(est)?|creepy|terrif(ying|ied)|curse[ds]?|witch(es)?|plague|disasters?|massacre|execution|torture|nightmare)\b/,
    asked: /\b(scary|spooky|creepy|horror|dark(er)?(?! (ages?|matter|energy))|eerie|disturbing)\b/g },
  beginner: { label: 'for beginners', not: 'may not be for beginners', topics: {}, title: /\b(beginners?|introduction|intro|basics|getting started|101|for everyone|from zero|simply)\b/,
    asked: /\b((for |im |like im )?(a |an |absolute |complete |total )*beginners?([ -]friendly)?|intro(duction)?|basics|newbie|like im (5|five)|from zero)\b/g },
  beautiful: { label: 'beautiful to look at', not: 'may not be that beautiful', topics: { 'film-making': .5, 'type-and-design': .5, 'planets-and-space': .5, 'while-you-eat': .5 }, title: /\b(beautiful|cinematic|scenic|stunning|landscapes?|4k|8k|hdr|aerial)\b/,
    asked: /\b((visually |really )?(beautiful|stunning|gorgeous|cinematic|scenic|pretty(?= (video|thing|place|picture)))|eye candy)\b/g },
  make: { label: 'makes you want to build something', not: 'may not show anything being made', topics: MAKING, title: /\b(build(ing)?|making|made|from scratch|how to make|restor(ing|ation)|handmade|diy)\b/,
    asked: /\b(inspir(e|es|ed|ing|ation)( me)?|creative|(make|build) something|hands ?-?on|diy|craft(s|y)?)\b/g },
}

const TEENS = { a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, twelve: 12, fifteen: 15, twenty: 20, thirty: 30, forty: 40, fourty: 40, fifty: 50, sixty: 60, ninety: 90 }
const N = `(\\d+(?:\\.\\d+)?|${Object.keys(TEENS).join('|')})`
const number = text => Number(text) || text.split(/[ -]/).reduce((sum, word) => sum + (TEENS[word] ?? 0), 0)
const HOURS = '(?:hours?|hrs?|h)', MINS = '(?:minutes?|mins?|m)'
const ENDLESS = 5 * 3600                   // as MAX_SECS in server/rank.py

const IGNORED = new Set(`a about actually after again all also am an and any anything are around as at available be because been before between bit but by can cant could
  days do doing dont during else episode episodes even ever feel feeling few find for free from get getting give go going gonna good got great had has have havent having hello help her here hey hi
  him his home how i id idea if ill im in into is isnt it its ive just kind kinda know let lets like little look looking lot lots made make maybe me minutes mood more most much must my myself need
  nice no not nothing now of off ok okay on one or other our out over perfect pick play please pls put quite rather really recommend right should show so some somebody someone something
  sort spare suggest sure thanks that the their them then there these they thing things think this those time to today tonight too topic topics tv type up us use very vid video videos
  vids wanna want was watch watched watching way we weekend well were what whats when where which while who will with without would yes you your youtube yet best seen morning evening afternoon night haven
  only did does didnt why work works working worth vs versus episode company alone anyone whatever movie vlog vlogs podcast podcasts talk talks am pm now while until till tell thats mins min hour hours minute sit stuff content clip clips film films movie movies`.split(/\s+/))

/** Names for the same thing. The first stands for all of them. */
const ALIASES = [['ww2', 'wwii', 'world war (?:2|two|ii)', 'second world war'], ['ww1', 'wwi', 'world war (?:1|one|i)', 'first world war'], ['ai', 'artificial intelligence'], ['ml', 'machine learning'],
  ['rl', 'reinforcement learning'], ['postgres', 'postgresql'], ['fine-tuning', 'fine ?tuning', 'finetuning']]
const SPELLED = { ww2: ['ww2', 'wwii', 'world war two', 'world war ii', 'second world war'], ww1: ['ww1', 'wwi', 'world war one', 'world war i', 'first world war'], ai: ['ai', 'artificial intelligence'],
  ml: ['ml', 'machine learning'], rl: ['rl', 'reinforcement learning'], postgres: ['postgres', 'postgresql'] }

/** Lower case without accents and apostrophes, so "I'm" and "im" are one word. */
const plain = text => String(text ?? '').normalize('NFKD').replace(/[\u0300-\u036f'’‘]/g, '').toLowerCase()
const stem = word => word.length > 3 ? word.replace(/(?<=[^aeiou])ies$/, 'y').replace(/(?<=[^su])s$/, '') : word
const wordsOf = text => plain(text).match(/[\p{L}\p{M}\p{N}+#]+/gu) ?? []

/** Writes every length as "<number> min". */
function inMinutes(text) {
  const all = (pattern, minutes) => { text = text.replace(new RegExp(`(?<![\\p{L}\\d.])${pattern}(?![\\p{L}\\d])`, 'gu'), (...found) => ` ${Math.round(minutes(...found.slice(1)))} min `) }
  text = text.replace(/(\d),(\d)/g, '$1.$2').replace(/½|1⁄2/g, '.5').replace(/\b(twenty|thirty|forty|fourty|fifty)[ -](one|two|three|four|five|six|seven|eight|nine)\b/g, number)
  all(`three[ -]quarters of an hour`, () => 45)
  all(`(?:a )?quarter (?:of )?an hour`, () => 15)
  all(`${N}(?: ${HOURS})? and a half(?: ${HOURS})?`, n => number(n) * 60 + 30)
  all(`(?:a )?half(?:[ -]an?)?[ -]hour`, () => 30)
  all(`(?:a )?couple (?:of )?hours`, () => 120)
  all(`${N}[ -]?${HOURS}(?: and)? ?${N}[ -]?${MINS}?`, (h, m) => number(h) * 60 + number(m))
  text = text.replace(new RegExp(`\\b${N} ?(-|–|to|or) ?${N}[ -]?${HOURS}\\b`, 'g'), (_, a, to, b) => `${number(a) * 60} - ${number(b) * 60} min `)
  all(`${N}[ -]?${HOURS}`, n => number(n) * 60)
  text = text.replace(new RegExp(`\\b${N}(?: min)? ?(-|–|to|or|and) ?${N}[ -]?${MINS}\\b`, 'g'), (_, a, to, b) => `${number(a)} - ${number(b)} min `)
  all(`${N}[ -]?${MINS}`, number)
  return text.replace(/ +/g, ' ')
}

/** What a request asks for: {time, moods, notMoods, topics, words, not, order}. time is {min, max, goal, label}, in seconds. */
function understand(request, topics = []) {
  let text = ` ${ALIASES.reduce((text, [word, ...others]) => text.replace(new RegExp(`\\b(?:${others.join('|')})\\b`, 'g'), word), inMinutes(plain(request).replace(/[“”"!?;()]/g, ' ').replace(/\s+/g, ' ')))} `
    .replace(/\bwatch(?= (?:repair|restor|mak|servic|movement))/g, 'watches')      // the kind on a wrist
  const wish = { any: false, withKids: false, time: null, moods: [], notMoods: [], topics: [], words: [], not: [], order: null }
  /** Takes a phrase out of the text, so nothing else reads it again. */
  const take = (pattern, run) => { text = text.replace(pattern, (...found) => run(...found) === false ? found[0] : ' , ').replace(/ +/g, ' ') }
  const time = (min, max, label, goal) => () => { wish.time ??= { min: min * 60, max: Math.min(ENDLESS, max * 60), goal: goal && goal * 60, label } }

  take(/(?:between )?\b(\d+) - (\d+) min\b/g, (_, a, b) => time(Math.min(a, b), Math.max(a, b), `${Math.max(a, b) < 60 ? Math.min(a, b) : duration(Math.min(a, b) * 60)} to ${duration(Math.max(a, b) * 60)}`)())
  take(/\b(?:under|less than|at most|max|maximum|up to|(?:no|not|nothing|never|isnt|dont want(?: it| anything)?)(?: any)? (?:more than|longer than|over|above)|shorter than|below|within) (\d+) min\b|\b(\d+) min (?:or less|or under|or shorter|max|maximum|tops|at most)\b/g,
    (_, a, b) => time(0, a ?? b, `at most ${duration((a ?? b) * 60)}`)())
  take(/\b(?:over|more than|at least|longer than|above|minimum) (\d+) min\b|\b(\d+) min ?(?:or more|or longer|plus|\+|at least|minimum)/g, (_, a, b) => time(a ?? b, 300, `at least ${duration((a ?? b) * 60)}`)())
  take(/(?:\b(?:about|around|roughly|exactly|like|maybe|only|just) )?\b(\d+) min\b/g, (_, n) => time(n * .6, n * 1.1, `about ${duration(n * 60)}`, Number(n))())

  // Said with "not", but asking for something
  const wants = mood => () => { if (!wish.moods.includes(mood)) wish.moods.push(mood) }
  take(/\bshort and sweet\b/g, time(0, 15, 'short'))
  take(/\b(?:not|nothing|isnt) (?:too |very |that |so )*long\b/g, time(0, 25, 'not too long'))
  take(/\b(?:not|nothing|isnt) (?:too |very |that |so )*short\b/g, time(20, 300, 'not too short'))
  take(/\b(?:not|nothing|isnt) (?:too |very |that |so )*(?:heavy|serious|hard|deep|complicated|difficult|intense|technical|demanding)\b|\b(?:dont|do not|cant|cannot) (?:want to |wanna |have to |need to )?(?:think|focus|concentrate)(?: (?:too )?(?:much|hard))?\b|\bwithout thinking\b|\blong (?:day|week|shift)\b/g, wants('easy'))
  take(/\b(?:not|nothing|isnt) (?:too |very |that |so )*boring\b/g, wants('curious'))
  take(MOODS.calm.asked, found => /no talking/.test(found) ? wants('calm')() : false)
  take(/\b(?:have|havent|not)(?: i| ive)?(?: \w+)? (?:seen|watched)(?: (?:yet|before))?\b|\b(?:not|im not|no) (?:sure|idea|clue)\b|\bnew to me\b/g, () => {})

  // Where and with whom. That is not what the video should be about.
  take(/\bwith (?:my |our |the |some |a )?(?:\w+ )?(?:kids?|children|child|son|daughter|toddler|nephew|niece)\b/g, () => { wish.withKids = true; wants('easy')() })
  take(/\bwith (?:my |our |the |some |a )?(?:girlfriend|boyfriend|gf|bf|wife|husband|partner|fianc\w+|friends?|family|parents|mum|mom|dad|mother|father|brother|sister|roommates?|flatmates?|date|guests|grandparents|grandma|grandpa)\b/g, wants('easy'))
  take(/\bbefore (?:my |a |the |our )?(?:next |first )?(?:meeting|work|class|school|call|interview|exam|flight|train)\b/g, () => {})
  take(/\b(?:have|got|on|for|during|in) (?:a |my |the )?(?:, )?(?:long )?(?:(?:train|bus|car|plane|metro|subway)(?: (?:ride|journey|trip))?|flight|commute|drive|journey|ride)\b|\blong (?:flight|commute|drive|train ride|bus ride|car ride|journey)\b/g, found => /long/.test(found) ? time(45, 300, 'long')() : undefined)
  take(/\b(?:something|anything|anyone|somewhere) new\b/g, () => {})

  // What to leave out
  take(/\b(?:no|not|nothing|without|except|avoid|hate|anything but|sick of|tired of|dont (?:show|give|want|like|need))((?: (?:too|very|about|any|more|on|a|an|the|to|with|that|is|in|it|want|like|me|us|see|watch))*) ([\p{L}\d+#]+)(?: (?:or|nor) (?:any |about )?([\p{L}\d+#]+))?/gu, (_, between, ...found) => {
    const said = found.slice(0, 2).filter(word => word && !IGNORED.has(word))
    if (!said.length) return false
    for (const word of said) {
      const moods = Object.keys(MOODS).filter(key => word.match(MOODS[key].asked))
      moods.length ? wish.notMoods.push(...moods) : wish.not.push(word)
    }
  })

  // Topics by name, before their words could be read as something else. "funny" stays a mood, also where a topic is called Comedy.
  for (const topic of [...topics].sort((a, b) => b.name.length - a.name.length)) {
    if (SECTIONS[topic.id] !== undefined && topic.id !== 'history') continue
    const name = wordsOf(topic.name).filter(word => !IGNORED.has(word)), said = wordsOf(text).map(stem)
    // "Watches and clocks" answers to either word, "Language and linguistics" too, but "AI agents" only to both.
    const either = /\band\b|,/.test(topic.name.toLowerCase())
    const parts = either ? plain(topic.name).split(/\band\b|,/).map(part => wordsOf(part).map(stem)).filter(part => part.length) : [name.map(stem)]
    const hit = parts.find(part => part.length && part.every(word => said.includes(word)))
    if (!hit) continue
    wish.topics.push({ id: topic.id, name: topic.name, words: hit })
    take(/[\p{L}\p{M}\p{N}+#]+/gu, word => hit.includes(stem(word)) ? undefined : false)
  }

  for (const [mood, { asked }] of Object.entries(MOODS)) take(asked, wants(mood))
  if (wish.moods.includes('eat')) wish.moods = wish.moods.filter(mood => mood !== 'easy')        // the same, said twice
  take(/\b(?:newest|latest|recent(?:ly)?|brand new|this (?:week|month|year)|new(?! (?:york|zealand|orleans|jersey|england|deal|testament|mexico|delhi|world|guinea)))\b/g, () => { wish.order = 'new' })
  take(/\b(?:older|classics?)\b/g, () => { wish.order = 'old' })
  take(/\b(?:quick|short|shorter|brief)(?! films?)\b/g, time(0, 15, 'short'))
  take(/\b(?:long|longer|feature ?-?length)\b/g, time(45, 300, 'long'))

  wish.any = /\b(anything|whatever|what (?:should|can|do|to)|something(?: good| nice| great)?|you (?:pick|choose|decide)|recommend|suggest)\b/.test(text)
  for (const word of wordsOf(text)) if (!IGNORED.has(word) && !/^(\d{1,3}|[a-z])$/.test(word) && !wish.words.includes(word)) wish.words.push(word)
  return wish
}

/** "45 minutes", "an hour", "1 hour and 30 minutes". */
function duration(secs) {
  const mins = Math.max(1, Math.round(secs / 60)), hours = Math.floor(mins / 60), rest = mins % 60
  if (!hours) return count(mins, 'minute')
  return rest ? `${count(hours, 'hour')} and ${count(rest, 'minute')}` : hours === 1 ? 'an hour' : count(hours, 'hour')
}

const isEmptyWish = wish => !wish.time && !wish.moods.length && !wish.topics.length && !wish.words.length && !wish.order && !wish.not.length && !wish.notMoods.length && !wish.any

/** What to ask the library for. Topics that fit no mood are left out, unless nothing else says where to look. */
function questionFor(wish, topics, picks) {
  const ids = new Set(wish.topics.map(t => t.id)), plainTopics = topics.filter(t => !t.section).map(t => t.id)
  for (const mood of wish.moods) for (const [id] of Object.entries(MOODS[mood].topics)) for (const one of id === '*' ? plainTopics : [id]) ids.add(one)
  if (!ids.size && !wish.words.length) for (const id of picks.length ? picks : topics.map(t => t.id)) ids.add(id)
  const { min, max } = wish.time ?? {}
  return { topics: topics.map(t => t.id).filter(id => ids.has(id)), words: [...new Set([...wish.words, ...wish.topics.flatMap(t => t.words)])].flatMap(word => SPELLED[word] ?? [word]),
    // Wider than asked, so there is something to offer when nothing fits exactly.
    ...(wish.time && { min: Math.floor(min * .6), max: Math.ceil(max * 1.25) }) }
}

const clamp = x => Math.max(0, Math.min(1, x))

/** How well a video fits one mood, from 0 to 1, and the word in its title that says so. */
function moodFit(mood, video, topics, isSection) {
  const { topics: fits, title } = MOODS[mood]
  const byTopic = Math.max(0, ...topics.map(id => fits[id] ?? (isSection(id) ? 0 : fits['*'] ?? 0)))
  const word = title && plain(`${video.title} ${video.channel ?? ''}`).match(title)?.[0]
  return { fit: Math.max(byTopic, word ? .85 : 0), word: byTopic < .6 && word }
}

/** How much of what was asked about is in the video: the title and the channel count fully, the description half. */
function wordFit(words, video, worth = () => 1) {
  const text = ` ${wordsOf(`${video.title} ${video.channel ?? ''}`).join(' ')} `, more = ` ${wordsOf(video.snippet).join(' ')} `
  const title = new Set(wordsOf(`${video.title} ${video.channel ?? ''}`).map(stem)), rest = new Set(wordsOf(video.snippet).map(stem))
  const found = words.map(w => (SPELLED[w] ?? []).some(s => text.includes(` ${s} `)) ? 1 : title.has(stem(w)) ? 1 : (SPELLED[w] ?? []).some(s => more.includes(` ${s} `)) ? .5 : rest.has(stem(w)) ? .5 : w.length > 4 && [...title].some(t => t.startsWith(stem(w))) ? .7 : 0)
  return { fit: found.reduce((sum, x, i) => sum + x * worth(words[i]), 0) / words.reduce((sum, w) => sum + worth(w), 0), inTitle: words.filter((w, i) => found[i] >= .7).map(w => (SPELLED[w] ?? []).find(s => text.includes(` ${s} `)) ?? w), absent: words.filter((w, i) => !found[i]) }
}

/** The three videos that fit a wish best, from the answer to questionFor().
    skip: ids that were offered already. Returns [video + topic, why]. */
function choose(wish, answer, { topics = [], picks = [], skip = [], now = Date.now() / 1000 } = {}) {
  const isAbout = (id, word) => { const t = topics.find(t => t.id === id); return wordsOf(`${t?.name} ${t?.group}`).map(stem).includes(stem(word)) }
  const isSection = id => topics.some(t => t.id === id && t.section)
  const pool = new Map()
  const add = (video, topic) => {
    if (!pool.has(video.id)) pool.set(video.id, { video, topics: [] })
    if (topic && !pool.get(video.id).topics.includes(topic)) pool.get(video.id).topics.push(topic)
  }
  for (const [topic, feed] of Object.entries(answer.feeds)) for (const video of feed) add(video, topic)
  for (const video of answer.found) add(video, video.topic)

  // A rare word says more about what was meant than a common one, as in server/ask.py.
  const worth = word => 1 / Math.log(2 + (SPELLED[word] ?? [word]).reduce((sum, w) => sum + (answer.counts?.[w] ?? 20), 0))
  const skipped = new Set(skip)
  const scored = [...pool.values()].filter(({ video }) => !skipped.has(video.id)).map(({ video, topics: its }) => {
    const moods = wish.moods.map(mood => ({ mood, ...moodFit(mood, video, its, isSection) }))
    const fits = moods.map(m => m.fit)
    // Half the average and half the weakest, so a video that fits everything a little beats one that misses something.
    const mood = fits.length ? (fits.reduce((a, b) => a + b, 0) / fits.length + Math.min(...fits)) / 2 : 1
    const said = wish.words.length ? wordFit(wish.words, video, worth) : null
    const named = wish.topics.map(t => ({ ...t, fit: its.includes(t.id) ? 1 : wordFit(t.words, video).fit * .9 }))
    const parts = [...(said ? [[said.fit, wish.words.reduce((sum, w) => sum + worth(w), 0)]] : []), ...named.map(t => [t.fit, .25])]
    const about = parts.length ? parts.reduce((sum, [fit, weight]) => sum + fit * weight, 0) / parts.reduce((sum, [, weight]) => sum + weight, 0) : 1
    const { min, max, goal } = wish.time ?? {}, { secs } = video
    const isOff = wish.time && (secs < min || secs > max + 30)
    const length = !wish.time ? (secs > 5400 ? .4 : 1) : isOff ? -.5 - Math.min(1, Math.abs(secs - (goal ?? (secs < min ? min : max))) / (goal ?? max)) : goal ? clamp(1 - Math.abs(secs - goal) / goal) : min ? 1 : clamp(secs / max * 2)
    const days = video.published_at ? (now - video.published_at) / 86400 : 365
    const order = wish.order === 'new' ? clamp(1 - days / 365) : wish.order === 'old' ? clamp(days / 3650) : 0
    return { video, its, moods, said, named, isOff, secs, about, total: 2.2 * about + 2 * mood + .8 * length + .5 * clamp(video.score) + 1.2 * order + (its.some(id => picks.includes(id)) ? .15 : 0) }
  }).filter(({ video, its }) => !wish.not.some(word => wordFit([word], video).fit > 0 || its.some(id => isAbout(id, word)))
    && ![...wish.notMoods, ...(wish.withKids ? ['funny', 'dark'] : [])].some(mood => moodFit(mood, video, its, isSection).fit >= .6))

  const left = scored.filter(s => s.about >= .4).sort((a, b) => b.total - a.total || (a.video.id < b.video.id ? -1 : 1))

  const chosen = []
  const take = isGood => { for (const s of left) if (chosen.length < 3 && !chosen.includes(s) && isGood(s)) chosen.push(s) }
  const isOpen = !wish.moods.length && !wish.words.length && !wish.topics.length      // then three topics are more of a choice than one
  const isNewTopic = s => !isOpen || !chosen.some(c => topicFor(c, wish) === topicFor(s, wish))
  const isNewChannel = s => !chosen.some(c => c.video.channel === s.video.channel)
  // What is clearly on the subject comes before another channel: "Tom Scott" is not any Scott.
  const isClear = s => s.about >= .75 * Math.max(0, ...left.map(s => s.about))
  take(s => !s.isOff && isClear(s) && isNewChannel(s) && isNewTopic(s))
  take(s => !s.isOff && isClear(s) && isNewChannel(s))
  take(s => !s.isOff && isClear(s))
  take(s => !s.isOff)
  take(isClear)
  return chosen.map(s => ({ ...s.video, topic: topicFor(s, wish), why: whyPicked(s, wish, topics) }))
}

const onTopic = (id, topics) => topics.find(t => t.id === id)?.section && id !== 'history' ? `is from “${topics.find(t => t.id === id).name}”` : `is on ${(topics.find(t => t.id === id)?.name ?? 'this').replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}`

/** Everything together: {wish, picks, missing}. ask: the api's method. missing: words the library has nothing on, when the picks go
    by the rest of the request. */
async function answerTo(request, { ask, topics, picks, skip }) {
  const wish = understand(request, topics)
  if (isEmptyWish(wish)) return { wish, picks: [], missing: '' }
  const question = questionFor(wish, topics, picks), answer = await ask(question)
  const isKnown = word => (SPELLED[word] ?? [word]).some(w => answer.counts?.[w] !== 0)
  const unknown = wish.words.filter(word => !isKnown(word)), known = { ...wish, words: wish.words.filter(isKnown) }
  const hasSubject = known.words.length || known.topics.length, hasRest = wish.time || wish.moods.length || wish.order
  if (hasSubject || !unknown.length) {
    const found = choose(known, answer, { topics, picks, skip })
    if (found.length || !hasSubject || skip?.length) return { wish: known, picks: found, missing: unknown.join(' ') }
  }
  if (wish.topics.length && wish.words.length) {            // "football history" without any football is still history
    const wider = { ...wish, words: [] }, found = choose(wider, answer, { topics, picks, skip })
    if (found.length) return { wish: wider, picks: found, missing: wish.words.join(' ') }
  }
  const missing = [...wish.topics.map(t => t.name), ...wish.words].join(' '), rest = { ...wish, topics: [], words: [] }
  return { wish: rest, picks: hasRest ? choose(rest, await ask(questionFor(rest, topics, picks)), { topics, picks, skip }) : [], missing }
}

/** The topic that had the most to do with the pick. It gives the card its name and colour. */
function topicFor({ its }, wish) {
  const worth = id => (wish.topics.some(t => t.id === id) ? 2 : 0) + wish.moods.reduce((sum, mood) => sum + (MOODS[mood].topics[id] ?? 0), 0)
  return [...its].sort((a, b) => worth(b) - worth(a))[0] ?? null
}

/** As one phrase only if the title has it that way. */
const quoted = (words, title) => plain(title).includes(words.join(' ')) ? `“${words.join(' ')}”` : listWords(words.map(word => `“${word}”`))

/** Short reasons for sentence() in deck.js, in the order of the request. What does not fit is said as well. */
function whyPicked({ video, moods, said, named, its, isOff, secs }, wish, topics) {
  const why = [], doubts = []
  if (wish.time && !isOff) why.push(`is ${duration(secs)} long`)
  if (isOff) doubts.push(`is ${secs < wish.time.min ? 'shorter' : 'longer'} than you asked for`)
  if (said?.fit) {
    const channel = new Set(wordsOf(video.channel).map(stem))
    why.push(said.inTitle.length && said.inTitle.every(w => channel.has(stem(w))) ? `is from ${video.channel}` : said.inTitle.length ? `has ${quoted(said.inTitle, video.title)} in its title` : `mentions ${wish.words.join(' ')} in its description`)
  }
  if (said?.fit && said.absent.length) doubts.push(`doesn’t mention ${listWords(said.absent.map(word => `“${word}”`))}`)
  for (const t of named) if (its.includes(t.id)) why.push(onTopic(t.id, topics)); else if (t.fit) why.push(`has ${quoted(t.words, video.title)} in its title`)
  for (const { mood, fit, word } of moods) {
    if (word) { if (!wish.words.includes(word)) why.push(`has “${word}” in its ${plain(video.title).includes(word) ? 'title' : 'channel name'}`) }
    else if (fit >= .6 && MOODS[mood].why) why.push(MOODS[mood].why)
    else if (fit >= .6) why.push(onTopic(topicFor({ its }, { topics: [], moods: [mood] }), topics))
    else doubts.push(MOODS[mood].not)
  }
  if (wish.order === 'new' && video.published_at) why.push(`came out ${age(video.published_at)}`)
  for (const t of named) if (!its.includes(t.id) && !t.fit) doubts.push(`isn’t on ${t.name.toLowerCase()}`)
  if (why.length + doubts.length < 3 && video.views < 25000) why.push('has under 25,000 views')
  const all = [...new Set([...why, ...doubts])]
  return all.length ? all : video.why ?? []
}

/** What was understood, as a list for the page. */
function readBack(wish) {
  const parts = [wish.time?.label, wish.withKids && 'with children around', ...wish.moods.map(mood => MOODS[mood].label), ...wish.topics.map(t => t.name), wish.words.length && `“${wish.words.join(' ')}”`,
    { new: 'new', old: 'older' }[wish.order], ...wish.notMoods.map(mood => `not ${MOODS[mood].label}`), ...wish.not.map(word => `no “${word}”`)].filter(Boolean)
  return parts.length || !wish.any ? [...new Set(parts)] : ['anything good']
}
