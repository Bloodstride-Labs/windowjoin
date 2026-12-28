import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {execute} from '../site/workbench/operation.mjs'
import {config} from '../site/workbench/config.mjs'
const sample=Object.fromEntries(config.fields.map(f=>[f.id,f.value]))
const check=(values={})=>execute({...sample,sample:true,...values},url=>readFile(url))
const result=await check()
assert.ok(result.report!==undefined||result.file)

assert.deepEqual(result.rows.map(x=>x.index),[1,2,-1,-1])
assert.equal(result.rows[2].result,'outside tolerance')
assert.equal(result.rows[3].result,'unknown group')
assert.equal((await check({direction:'forward'})).rows[2].age,-3)
await assert.rejects(check({doc:'{}'}))

console.log('Windowjoin workbench checks passed')
