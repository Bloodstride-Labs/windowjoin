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
