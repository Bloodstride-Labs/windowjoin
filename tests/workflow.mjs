import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {run} from '../tools/join.mjs'
const raw=await readFile(new URL('../examples/input.json',import.meta.url))
const input=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(raw))

assert.deepEqual(run(input).map(x=>x.index),[1,2,-1])
assert.deepEqual(run({...input,direction:'forward'}).map(x=>x.index),[-1,2,0])
assert.equal(run({...input,exact:false})[1].index,-1)
assert.equal(run({...input,history:[]})[0].reading,null)
assert.equal(run({...input,events:[{group:'X',time:5}]})[0].index,-1)
assert.throws(()=>run({...input,tolerance:-1}))

console.log('windowjoin workflow checks passed')
