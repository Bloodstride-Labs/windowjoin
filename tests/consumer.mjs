import assert from 'node:assert/strict'
import {join} from '@bloodstride-labs/windowjoin'
assert.equal(join({history:[{group:'a',time:1}],events:[{group:'a',time:2} ]})[0].index,0)
import {run} from '@bloodstride-labs/windowjoin/workflow'
assert.equal(typeof run,'function')

import {prepare} from '@bloodstride-labs/windowjoin'
const session=prepare([{group:'x',time:10}])
assert.equal(session.query([{group:'x',time:12}])[0].index,0)
assert.deepEqual([...session.ranges([{group:'x',start:10,end:11}])[0]],[0])
session.close()
