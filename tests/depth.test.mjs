import assert from 'node:assert/strict';
import { test } from 'node:test';
import { deflateRawSync } from 'node:zlib';
import { Depth } from '../btcflow/l2.mjs';

const snapshot = {s:{coin:'BTC', time:1000, levels:[
  [{px:'99',sz:'1'},{px:'98',sz:'2'},{px:'97',sz:'1'}],[{px:'101',sz:'1'}]]}};
const diff = {c:'BTC',t:1100,r:[[0,2],[]],l:[[{p:'98',s:'5'},{p:'100',s:'1'}],[]]};
for (const compressed of [false,true]) {
  test('rebuild price levels, compressed=' + compressed, () => {
    const b = new Depth();
    const original = b.update(snapshot);
    const frame = compressed ? {c:deflateRawSync(JSON.stringify(diff)).toString('base64')} : {u:diff};
    assert.deepEqual(b.update(frame).levels[0], [{px:'100',sz:'1'},{px:'98',sz:'5'}]);
    assert.equal(original.levels[0].length,3);
  });
}
test('reject diffs before snapshot, invalid removal indexes and crossed books', () => {
  const b = new Depth();
  assert.throws(()=>b.update({u:diff}));
  b.update(snapshot);
  assert.throws(()=>b.update({u:{...diff,r:[[20],[]]}}));
  assert.throws(()=>b.update({u:{...diff,l:[[{p:'102',s:'1'}],[]]}}));
});
