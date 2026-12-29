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

const first={group:'A',time:10,value:0}
const history=[first,{group:'A',time:5,value:42}]
const events=[{group:'A',time:11},{group:'X',time:11},{group:'A',time:13}]
assert.deepEqual(run({history,events,tolerance:2}),[
  {event:events[0],index:0,reading:first},
  {event:events[1],index:-1,reading:null},
  {event:events[2],index:-1,reading:null},
])

console.log('windowjoin workflow checks passed')

import {prepare} from '../node.mjs'
{
  const rows=[...history,{group:'A',time:10,value:9}]
  const session=prepare(rows,{capacity:3})
  const bytes=session.memoryBytes
  const probes=[...events.slice(0,2),{group:'A',time:10}]
  for(const direction of ['backward','forward','nearest'])for(const exact of [true,false]){
    const options={direction,exact,tolerance:3}
    assert.deepEqual(session.query(probes,options),run({history:rows,events:probes,...options}))
  }
  rows[2].value=13
  for(let i=0;i<1000;i++)assert.equal(session.query(probes)[0].reading.value,9)
  assert.equal(session.memoryBytes,bytes)
  assert.deepEqual(session.query([]),[])
  assert.throws(()=>session.query([...events,...events]))
  assert.throws(()=>session.query(probes,{tolerance:-1}))
  session.close()
  session.close()
  assert.equal(session.memoryBytes,0)
  assert.throws(()=>session.query([]),/closed/)
  const empty=prepare([])
  assert.deepEqual(empty.query(events),run({history:[],events}))
  empty.close()
}

{
  const db=prepare([{group:'a',time:4},{group:'a',time:4}])
  const probe=(time,maxAge)=>({group:'a',time,maxAge})
  const results=db.explain([probe(5,1),probe(5,0),probe(3,1),{group:'b',time:1}])
  assert.deepEqual(results.map(x=>x.reason),['matched','outside-budget','no-eligible-reading','unknown-group'])
  assert.equal(results[0].index,1)
  assert.equal(results[0].age,1)
  assert.equal(db.explain([probe(3,1)],{direction:'forward'})[0].age,-1)
  assert.equal(db.explain([probe(4,1)],{exact:false})[0].reason,'no-eligible-reading')
  assert.throws(()=>db.explain([probe(1,-1)]))
  db.close()
  assert.throws(()=>db.explain([]))
}

// Keep the README example executable from a fresh checkout.
await import('../examples/first-run.mjs')
