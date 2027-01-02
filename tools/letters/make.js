// Draws the pictures of the mails: node tools/letters/make.js [name ...]. Needs Playwright and ffmpeg. The results are in git.
const { chromium } = require('playwright'), { execFileSync } = require('child_process'), fs = require('fs'), os = require('os'), path = require('path')
const OUT = path.join(__dirname, '../../hosted/letters'), FRAMES = 24, TURNS = 3, COLORS = 48        // few colours: Gmail removes some of them again
const ffmpeg = (...a) => execFileSync('ffmpeg', ['-v', 'error', '-y', ...a])
;(async () => {
  const browser = await chromium.launch()
  const named = process.argv.slice(2), tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'letters-'))
  const open = async scale => { const p = await browser.newPage({ viewport: { width: 700, height: 700 }, deviceScaleFactor: scale }); await p.goto('file://' + path.join(__dirname, 'pictures.html')); await p.evaluate(() => Promise.all(['900 20px Besley', '600 20px Archivo'].map(f => document.fonts.load(f)))); return p }
  const moving = await open(1.5), still = await open(2)
  for (const name of named.length ? named : await still.evaluate(() => Object.keys(PICTURES))) {
    const gif = name.endsWith('.gif'), page = gif ? moving : still
    for (let i = 0; i < (gif ? FRAMES : 1); i++) {
      await page.evaluate(([n, t]) => show(n, t), [name, i / FRAMES])
      await page.locator('#stage > svg').screenshot({ path: path.join(tmp, `${i}.png`) })
    }
    // 6 hundredths a frame, so a turn takes 1.44 seconds. Three turns, and it rests before the 5 seconds that WCAG 2.2.2 allows.
    if (gif) ffmpeg('-framerate', '100/6', '-i', path.join(tmp, '%d.png'), '-frames:v', FRAMES, '-filter_complex', `split[a][b];[a]palettegen=max_colors=${COLORS}:reserve_transparent=0:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle`, '-loop', TURNS - 1, path.join(OUT, name))
    else ffmpeg('-i', path.join(tmp, '0.png'), '-filter_complex', 'split[a][b];[a]palettegen=max_colors=64:reserve_transparent=0[p];[b][p]paletteuse=dither=none', '-frames:v', '1', '-update', '1', path.join(OUT, name))
    console.log(name, Math.round(fs.statSync(path.join(OUT, name)).size / 1024) + ' KB')
  }
  await browser.close(); fs.rmSync(tmp, { recursive: true })
})()
