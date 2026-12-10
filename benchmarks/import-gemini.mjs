import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";

const revision = "3c3895f231695220b6272e8c91295807d2ce02c5";
const read = name => JSON.parse(execFileSync("git", ["show", revision + ":benchmarks/phase1/" + name], {
  encoding: "utf8", maxBuffer: 8 * 1024 * 1024
}), (_key, value, context) => typeof value === "number" ? { int: context.source } : value);
const corpus = read("corpus_phase1.json").tasks;
const vectors = new Map(read("test_vectors.json").vectors.map(row => [row.task_id, row]));
const rows = [];
for (const t of corpus.filter(t => t.status === "executable_v0_1")) {
  const v = vectors.get(t.id);
  assert.equal(v.entry_fn, t.entry_fn);
  const cases = [...v.public_vectors, ...v.hidden_vectors].map(item => ({
    args: item.args,
    value: item.expected_trap ? null : { type: t.return_type,
      value: t.return_type === "int" ? item.expected.int : (item.expected ?? null) },
    output: item.expected_stdout ?? "", code: item.expected_trap ?? null
  }));
  rows.push({
    id: t.id,
    entry: t.entry_fn,
    source: t.source.infija,
    exp04: t.source.exp04_type_inferred,
    exp05: t.source.exp05_tokenizer_aware_ops,
    exp07: t.source.exp07_fixed_arity_prefix,
    arbol: t.source.arbol,
    cases,
  });
}
assert.equal(rows.length, 43);
assert.equal(rows.reduce((n, r) => n + r.cases.length, 0), 214);
const file = new URL("../frontend/tests/gemini.jsonl", import.meta.url);
const data = rows.map(r => JSON.stringify(r)).join("\n") + "\n";
if (process.argv.includes("--verify")) assert.equal(readFileSync(file, "utf8").replaceAll("\r\n", "\n"), data);
else writeFileSync(file, data);
console.log("43 tasks (infija, exp04, exp05, exp07, arbol), 214 public repository vectors, revision " + revision);
