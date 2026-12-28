import {readFile,stat} from 'node:fs/promises'
import {pathToFileURL} from 'node:url'
import {snapshot} from '../site/kernel.mjs'
const kernel=await WebAssembly.compile(await readFile(new URL('../site/windowjoin.wasm',import.meta.url)))

export function run({history,events,direction='backward',exact=true,tolerance=Number.MAX_SAFE_INTEGER}){
  const mode=['backward','forward','nearest'].indexOf(direction)
  const row=v=>v&&typeof v.group==='string'&&Number.isSafeInteger(v.time)
  if(![history,events].every(a=>Array.isArray(a)&&a.length<=100000&&a.every(row))||
    mode<0||typeof exact!=='boolean'||!Number.isSafeInteger(tolerance)||tolerance<0)
    throw TypeError('Check history, events, direction, exact and tolerance')
  const groups=new Map()
  for(const item of history)if(!groups.has(item.group))groups.set(item.group,groups.size)
  // The snapshot holds one arena. A fresh instance scopes it to this batch.
  const find=history.length?snapshot(new WebAssembly.Instance(kernel).exports,
    history.map(v=>groups.get(v.group)),history.map(v=>v.time)):null
  return events.map(event=>{
    const id=groups.get(event.group)
    const index=id===undefined?-1:find(id,event.time,mode,exact,tolerance)
    return {event,index,reading:index<0?null:history[index]}
  })
}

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
