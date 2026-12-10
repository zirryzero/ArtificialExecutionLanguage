import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { getEncoding } from "js-tiktoken";

// Shared with the Rust execution/conformance suite. Static source tokens only.
const local = (name) => new URL(name, import.meta.url);
const cases = JSON.parse(readFileSync(local("cases.json"), "utf8"));
const corpus = JSON.parse(readFileSync(local("../phase1/corpus_phase1.json"), "utf8"));
const installed = JSON.parse(readFileSync(local("../node_modules/js-tiktoken/package.json"), "utf8"));
assert.equal(installed.version, "1.0.21");
assert.equal(cases.length, 10);
assert.equal(new Set(cases.map(c => c.id)).size, cases.length);

const totals = {};
const rows = [];
for (const name of ["o200k_base", "cl100k_base", "p50k_base"]) {
  const encoding = getEncoding(name);
  const sum = { exp05: 0, packed: 0, renamed_exp05: 0, python: 0, rust: 0 };
  for (const c of cases) {
    const t = corpus.tasks.find(t => t.id === c.id);
    assert.equal(t.status, "executable_v0_1");
    const sources = {
      exp05: t.source.exp05_tokenizer_aware_ops,
      packed: c.packed,
      renamed_exp05: c.renamed_exp05,
      python: t.source.python,
      rust: t.source.rust,
    };
    const counts = {};
    for (const [variant, source] of Object.entries(sources)) {
      const ids = encoding.encode(source);
      assert.equal(encoding.decode(ids), source);
      sum[variant] += ids.length;
      counts[variant] = ids.length;
    }
    rows.push({ encoding: name, task: c.id, counts });
  }
  totals[name] = sum;
}
assert.equal(totals.o200k_base.exp05, 309);
assert.equal(totals.o200k_base.packed, 263);
assert.equal(totals.cl100k_base.packed, 263);
assert.equal(totals.p50k_base.packed, 281);
console.log(JSON.stringify({ scope: "static source only, no live LLM or edit protocol overhead", tokenizer: installed.version, totals, rows }, null, 2));
