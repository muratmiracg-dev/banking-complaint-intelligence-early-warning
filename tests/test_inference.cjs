const assert = require('node:assert/strict');
const fs = require('node:fs');
const {classify, tokens} = require('../web/inference.js');
const model = JSON.parse(fs.readFileSync('artifacts/model.json','utf8'));
const cases = JSON.parse(fs.readFileSync('tests/inference_cases.json','utf8'));
let comparisons=0;
for(const example of cases){
  const actual=classify(model,example.text);
  for(const target of ['product','issue']){
    assert.equal(actual[target].label,example.expected[target].label);
    assert.ok(Math.abs(actual[target].confidence-example.expected[target].confidence)<1e-7);
    assert.equal(actual[target].review,example.expected[target].review);
    comparisons++;
  }
}
// Python's regex classes are Unicode-aware; the browser must tokenise exactly like it.
const tokenCases = JSON.parse(fs.readFileSync('tests/tokenization_cases.json','utf8'));
for(const example of tokenCases){
  assert.deepEqual(tokens(example.text), example.tokens, JSON.stringify(example.text));
}
assert.throws(()=>classify(model,'no'),/five words/);
assert.throws(()=>classify(model,'qqzv qqzv qqzv qqzv qqzv'),/recognized vocabulary/);
console.log(`${comparisons} browser/Python model comparisons and ${tokenCases.length} tokenisation cases passed; invalid inputs rejected.`);
