import {processData} from '../site/workbench/bridge.mjs'
import {readFile,stat} from 'node:fs/promises'
import {pathToFileURL} from 'node:url'

const kernel=await WebAssembly.compile(await readFile(new URL('../site/windowjoin.wasm',import.meta.url)))

export const run=(...args)=>processData(kernel,...args)

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  try{
    const [source,...options]=process.argv.slice(2)
    if(!source)throw Error('Usage: node tools/join.mjs INPUT ')
    const info=await stat(source)
    if(!info.isFile()||info.size>8*1024*1024)throw Error('Expected a regular file within the size limit')
    const raw=await readFile(source)
    if(raw.length>8*1024*1024)throw Error('File grew beyond the size limit')
    const input=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(raw))
    console.log(JSON.stringify(run(input,...options)))
  }catch(error){
    console.error(error.message)
    process.exitCode=1
  }
}

function checkRows(rows,limit) {
  if(!Array.isArray(rows)||rows.length>limit)throw RangeError('Invalid batch length')
  for(const row of rows)if(typeof row?.group!=='string'||!Number.isSafeInteger(row.time))
    throw TypeError('Expected string group and safe integer time')
}

export function prepare(history,{capacity=4096}={}) {
  checkRows(history,100000)
  if(!Number.isInteger(capacity)||capacity<1||capacity>100000)throw RangeError('Invalid capacity')
  const groups=new Map()
  let rows=history.map(row=>Object.freeze({...row}))
  for(const row of rows)if(!groups.has(row.group))groups.set(row.group,groups.size)
  const n=rows.length,bytes=8*(5*n+3*capacity)
  let e=new WebAssembly.Instance(kernel).exports
  const base=e.blood_alloc(bytes,8)
  if(!base)throw RangeError('Cannot allocate lookup arena')
  const t=base+8*n,keys=t+8*n,ticks=keys+8*n,ids=ticks+8*n
  const qg=ids+8*n,qt=qg+8*capacity,out=qt+8*capacity
  const view=(ptr,k)=>new BigInt64Array(e.memory.buffer,ptr,k)
  function close(){
    if(!e)return
    e.blood_free(base,bytes)
    e=null
    rows=null
    groups.clear()
  }
  if(n){
    view(base,n).set(rows.map(row=>BigInt(groups.get(row.group))))
    view(t,n).set(rows.map(row=>BigInt(row.time)))
    if(e.wj_order(base,n,t,n,0,0,0,keys,n,ids,n)!==BigInt(n+1)||
       e.wj_gather(base,n,t,n,ids,n,keys,n,ticks,n)!==1){
      close()
      throw Error('Cannot index history')
    }
  }
  function query(events,{direction='backward',exact=true,tolerance=Number.MAX_SAFE_INTEGER}={}){
    if(!e)throw Error('Session closed')
    checkRows(events,capacity)
    const mode=['backward','forward','nearest'].indexOf(direction)
    if(mode<0||typeof exact!=='boolean'||!Number.isSafeInteger(tolerance)||tolerance<0)
      throw TypeError('Check direction, exact and tolerance')
    const m=events.length
    if(!m||!n)return events.map(event=>({event,index:-1,reading:null}))
    const g=view(qg,m),times=view(qt,m)
    for(let i=0;i<m;i++){
      g[i]=BigInt(groups.get(events[i].group)??-1)
      times[i]=BigInt(events[i].time)
    }
    if(e.wj_query(keys,n,ticks,n,ids,n,qg,m,qt,m,0,0,mode,Number(exact),0,
      BigInt(tolerance),out,m)!==1)throw Error('Lookup failed')
    const matches=view(out,m)
    return events.map((event,i)=>{
      const index=Number(matches[i])
      return {event,index,reading:index<0?null:rows[index]}
    })
  }

  function explain(events,options={}){
    const {tolerance=Number.MAX_SAFE_INTEGER,...policy}=options
    const hits=query(events,policy)
    if(!Number.isSafeInteger(tolerance)||tolerance<0)throw RangeError('Invalid tolerance')
    return hits.map(({event,index,reading})=>{
      const budget=event.maxAge===undefined?tolerance:event.maxAge
      if(!Number.isSafeInteger(budget)||budget<0)throw RangeError('Invalid event maxAge')
      const miss=reason=>({event,index:-1,reading:null,matchedTime:null,age:null,reason})
      if(!reading)return miss(groups.has(event.group)?'no-eligible-reading':'unknown-group')
      const age=event.time-reading.time
      if(Math.abs(age)>budget)return miss('outside-budget')
      return {event,index,reading,matchedTime:reading.time,age,reason:'matched'}
    })
  }
  function brackets(events,{before=Number.MAX_SAFE_INTEGER,after=Number.MAX_SAFE_INTEGER,exact=true}={}){
    const past=query(events,{direction:'backward',tolerance:before,exact})
    const future=query(events,{direction:'forward',tolerance:after,exact})
    return past.map(({event,index:left,reading:previous},i)=>{
      const {index:right,reading:next}=future[i]
      const status=left<0 ? (right<0?'missing':'next-only') :
        (right<0?'previous-only':previous.time===next.time?'exact':'bracketed')
      return {event,status,left,right,previous,next,
        beforeTicks:previous===null?null:event.time-previous.time,
        afterTicks:next===null?null:next.time-event.time}
    })
  }
  return {query,explain,brackets,close,get memoryBytes(){return e?.memory.buffer.byteLength??0}}
}
