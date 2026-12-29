import assert from 'node:assert/strict'
import { join } from '../node.mjs'

const history = [
  {group: 'A', time: 10, price: 101},
  {group: 'B', time: 14, price: 0}
]
const events = [{group: 'A', time: 12}, {group: 'A', time: 14}, {group: 'B', time: 14}]
const quotes = join({history, events, tolerance: 2})
const prices = quotes.map(row => row.reading?.price ?? 'missing')
assert.deepEqual(prices, [101, 'missing', 0])
console.log(prices.join(', '))
