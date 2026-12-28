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
  try{
    const results=db.explain([probe(5,1),probe(5,0),probe(3,1),{group:'b',time:1}])
    assert.deepEqual(results.map(x=>x.reason),['matched','outside-budget','no-eligible-reading','unknown-group'])
    assert.equal(results[0].index,1)
    assert.equal(results[0].age,1)
    assert.equal(db.explain([probe(3,1)],{direction:'forward'})[0].age,-1)
    assert.equal(db.explain([probe(4,1)],{exact:false})[0].reason,'no-eligible-reading')
    assert.throws(()=>db.explain([probe(1,-1)]))
    // Same timestamp, different maxAge: the signed age is 1 (5 minus 4), so
    // the first event matches exactly at its budget and the second is
    // outside its budget even with a loose batch tolerance.
    const [fresh,stale]=db.explain([probe(5,1),probe(5,0)],{tolerance:10})
    assert.deepEqual(fresh,{event:{group:'a',time:5,maxAge:1},index:1,reading:{group:'a',time:4},matchedTime:4,age:1,reason:'matched'})
    assert.deepEqual(stale,{event:{group:'a',time:5,maxAge:0},index:-1,reading:null,matchedTime:null,age:null,reason:'outside-budget'})
    // maxAge replaces the batch tolerance rather than combining with it.
    assert.equal(db.explain([probe(5,1)],{tolerance:0})[0].reason,'matched')
    assert.equal(db.explain([{group:'a',time:5}],{tolerance:0})[0].reason,'outside-budget')
    assert.equal(db.explain([{group:'a',time:5}],{tolerance:1})[0].age,1)
  }finally{
    db.close()
  }
  assert.throws(()=>db.explain([]))
}
