// A sum that takes a computer about a second, so that filling in the form a thousand times takes long. Here in its own thread, so the record keeps turning.
// Gets {puzzle, bits} and looks for the number after which SHA-256 of "puzzle:number" begins with so many zero bits. hosted/early.py checks it.
'use strict'
const K = [], START = []
for (let n = 2; K.length < 64; n++) {
  let isPrime = true
  for (let i = 2; i * i <= n; i++) if (n % i === 0) isPrime = false
  if (!isPrime) continue
  const part = x => (x - Math.floor(x)) * 2 ** 32 | 0
  if (START.length < 8) START.push(part(Math.sqrt(n)))
  K.push(part(Math.cbrt(n)))
}
const w = new Int32Array(64)
/** The first 32 bits of the SHA-256 of a text of up to 55 letters. */
function firstBits(text) {
  w.fill(0, 0, 16)
  for (let i = 0; i < text.length; i++) w[i >> 2] |= text.charCodeAt(i) << 24 - i % 4 * 8
  w[text.length >> 2] |= 128 << 24 - text.length % 4 * 8; w[15] = text.length * 8
  for (let i = 16; i < 64; i++) {
    const a = w[i - 15], b = w[i - 2]
    w[i] = w[i - 16] + w[i - 7] + ((a >>> 7 | a << 25) ^ (a >>> 18 | a << 14) ^ a >>> 3) + ((b >>> 17 | b << 15) ^ (b >>> 19 | b << 13) ^ b >>> 10)
  }
  let [a, b, c, d, e, f, g, h] = START
  for (let i = 0; i < 64; i++) {
    const s = h + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + (e & f ^ ~e & g) + K[i] + w[i] | 0
    const t = ((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + (a & b ^ a & c ^ b & c) | 0
    h = g; g = f; f = e; e = d + s | 0; d = c; c = b; b = a; a = s + t | 0
  }
  return START[0] + a >>> 0
}
onmessage = ({ data: { puzzle, bits } }) => {
  let n = 0
  while (firstBits(puzzle + ':' + n) >>> 32 - bits) n++
  postMessage(puzzle + ':' + n)
}
