'use strict';
/* Statements and expressions of ECMAScript 2025, with automatic semicolon insertion. */
var legacy = 1, other
let count = 0
const big = 123n + 0xFFn
const numbers = [1_000_000, 0x1F, 0o17, 0b1010, 1e-7, .5, 5., 017, 08, 1.5e+10]
const strings = ['a\'b', "\u{1F600}", '\x41', '\0', 'line\
continued', "tab\there"]
const regexes = [/ab+c/gi, /[/\]]+/u, /\d{3}-\d{4}/, /(?<year>\d{4})/dgimsuy]
const division = count / 2 / 3, again = (count) / 2
let template = `plain`, nested = `a${`b${`c${count}`}`}d`, multi = `line 1
line 2 ${big} end`
let tagged = String.raw`C:\path\${count}`

label: for (let i = 0, j = 10; i < j; i++, j--) {
  if (i === 3) continue label
  else if (i === 7) break label
  else {
    count += i
  }
}

for (const key in {a: 1, b: 2}) count++
for (const [index, value] of ['x', 'y'].entries()) count += index + value.length
for (;;) { break }
for (var v of []) {}
for (let k in globalThis) {}

async function consume(stream: AsyncIterable<number>): Promise<number> {
  let total = 0
  for await (const chunk of stream) total += chunk
  await using handle = await openHandle()
  using resource = openResource()
  return total
}

function* generate(limit: number): Generator<number, void, unknown> {
  let n = 0
  while (n < limit) yield n++
  yield* [1, 2, 3]
  const received = yield
  return received
}

do {
  count--
} while (count > 0)
do count++; while (count < 3) count = 0

switch (count) {
  case 0:
  case 1: {
    break
  }
  case 2:
    count = 3
    // falls through
  default:
    count = 4
}

try {
  JSON.parse('{')
} catch {
  count = -1
} finally {
  count = Math.max(count, 0)
}

try {
  throw new TypeError('bad')
} catch (error: unknown) {
  if (error instanceof TypeError) console.error(error.message)
}

const user = {name: 'Ada', 'quoted key': 1, [`computed${count}`]: 2, count, method() { return this.name }, get upper() { return this.name.toUpperCase() }, set upper(value: string) {}, async fetch() {}, *gen() {}, async *agen() {}, ...{spread: true}}
const {name, address: {city = 'Paris'} = {}, ...restOfUser} = user as any
const [first, , third = 3, ...tail] = numbers
let a = 1, b = 2;
[a, b] = [b, a]
const optional = user?.method?.() ?? user?.['quoted key'] ?? null
let assignment = 0
assignment ||= 1
assignment &&= 2
assignment ??= 3
assignment **= 2
assignment >>= 1
assignment >>>= 1
assignment <<= 2
const conditional = a > b ? a : b < 0 ? -b : b
const arrow = (x: number, y = 2, ...rest: number[]): number => x + y + rest.length
const single = x => x * 2
const asyncArrow = async (url: string) => { const response = await fetch(url); return response.ok }
const asyncSingle = async value => value
const objectArrow = () => ({value: 1})
const typed = (input: unknown): input is string => typeof input === 'string'
const voided = void 0, typed2 = typeof a, deleted = delete (user as any).name
const unary = !a, bitwise = ~a, plus = +'3', minus = -a, pre = ++a, post = a++
const exponent = 2 ** 3 ** 2
const inCheck = 'name' in user && user instanceof Object
const sequence = (a++, b++, a + b)
const newTarget = function () { return new.target }
const created = new Date, createdWithArgs = new Date(2020, 1), chained = new (class {})()
const comma = [a, b,]
const empty = {}
;[1, 2].forEach(n => count += n)
;(function iife() {})()
let x = 1
let y = x
++count
const notCalled = a
(b as any)
with (Math) {}
debugger
if (a) {} else {}
if (a) b++
else a++
let ambiguous = a < b, other2 = a > b
let shifted = a >> 1 >>> 2 << 3
let comparisons = a >= b && a <= b
let regexAfterParen = (count) / 2
if (count) /x/.test('x')
const result = count
  ? 'yes'
  : 'no'
function last() {
  return (
    count
  )
}
