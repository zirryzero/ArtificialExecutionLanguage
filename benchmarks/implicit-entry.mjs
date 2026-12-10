import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { getEncoding } from "js-tiktoken";

const file = name => new URL(name, import.meta.url);
const read = name => JSON.parse(readFileSync(file(name), "utf8"));
const hash = text => createHash("sha256").update(text).digest("hex");
const corpus = read("corpus.json");
const lock = read("package-lock.json").packages["node_modules/js-tiktoken"];
const installed = read("node_modules/js-tiktoken/package.json");
assert.equal(installed.version, lock.version);
const encoding = getEncoding("o200k_base");
const rows = corpus.cases.map(({ id, source: { infija } }) => {
  const entry = /^main\(\):unit=/gm;
  assert.equal([...infija.matchAll(entry)].length, 1);
  const implicit = infija.replace(entry, "");
  return { case: id, source_sha256: hash(infija), hypothetical_source: implicit,
    explicit: encoding.encode(infija).length, implicit: encoding.encode(implicit).length };
});
const total = key => rows.reduce((n, row) => n + row[key], 0);
const result = { schema: 1, mode: "fixed_corpus_ablation", corpus_sha256: hash(JSON.stringify(corpus)),
  tokenizer: installed.name, version: installed.version, integrity: lock.integrity, encoding: "o200k_base",
  rows, totals: { explicit: total("explicit"), implicit: total("implicit") } };
if (process.argv.includes("--verify")) assert.deepEqual(read("implicit-entry.json"), result);
else writeFileSync(file("implicit-entry.json"), JSON.stringify(result, null, 2) + "\n");
console.log(result.totals);
