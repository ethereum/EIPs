// SPDX-License-Identifier: CC0-1.0
// Reproducible check of the EIP-8538 worst case vectors. Reads the vector file
// and confirms each valid signature verifies and each worst case invalid
// signature is rejected, in the pure variant with an empty context that the
// precompiles use. Run: npm i @noble/post-quantum@0.8.0 && node verify-assets.mjs
import * as slh from '@noble/post-quantum/slh-dsa.js';
import { readFileSync } from 'node:fs';
const EMPTY = new Uint8Array(0);
const hex = h => Uint8Array.from(h.match(/../g).map(b => parseInt(b, 16)));
const name = ps => ps.toLowerCase().replace('slh-dsa-', 'slh_dsa_').replace(/-/g, '_');
const data = JSON.parse(readFileSync(new URL('./worst-case-vectors.json', import.meta.url)));
let pass = 0, fail = 0;
for (const v of data.vectors) {
  const A = slh[name(v.parameterSet)];
  const pk = hex(v.publicKey), msg = hex(v.message);
  const okValid = A.verify(hex(v.valid.signature), msg, pk, { context: EMPTY }) === true;
  const okInvalid = A.verify(hex(v.worstCaseInvalid.signature), msg, pk, { context: EMPTY }) === false;
  (okValid ? pass : fail++) && pass++;
  okInvalid ? pass++ : fail++;
  console.log(`${v.parameterSet}  valid->1 ${okValid?'ok':'FAIL'}  invalid->0 ${okInvalid?'ok':'FAIL'}  (ref hash calls ${v.valid.referenceHashCalls}/${v.worstCaseInvalid.referenceHashCalls}, ceiling ${v.structuralCeilingHashCalls})`);
}
console.log(fail === 0 ? 'RESULT all vectors verify as expected' : `RESULT ${fail} failures`);
process.exit(fail === 0 ? 0 : 1);
