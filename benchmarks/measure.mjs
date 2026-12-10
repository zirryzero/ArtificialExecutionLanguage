import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { getEncoding } from "js-tiktoken";

const local = (name) => new URL(name, import.meta.url);
const sha256 = (s) => createHash("sha256").update(s).digest("hex");
const corpus = JSON.parse(readFileSync(local("corpus.json"), "utf8"));
const lock = JSON.parse(readFileSync(local("package-lock.json"), "utf8"));
const installed = JSON.parse(readFileSync(local("node_modules/js-tiktoken/package.json"), "utf8"));
const encoder = lock.packages["node_modules/js-tiktoken"];
assert.equal(installed.version, encoder.version);
assert.equal(new Set(corpus.cases.map((c) => c.id)).size, corpus.cases.length);

const names = ["p50k_base", "cl100k_base", "o200k_base"];
const rows = [];
const totals = {};
for (const name of names) {
  const encoding = getEncoding(name);
  totals[name] = Object.fromEntries(corpus.variants.map((variant) => [variant, 0]));
  for (const item of corpus.cases) {
    assert.deepEqual(Object.keys(item.source).sort(), [...corpus.variants].sort());
    for (const variant of corpus.variants) {
      const source = item.source[variant];
      assert.ok(source.length > 0 && !source.includes("\r") && !source.endsWith("\n"));
      const ids = encoding.encode(source);
      assert.equal(encoding.decode(ids), source);
      rows.push({ case: item.id, variant, encoding: name, source_sha256: sha256(source),
        utf8_bytes: Buffer.byteLength(source), tokens: ids.length });
      totals[name][variant] += ids.length;
    }
  }
}
const result = {
  schema: 1, mode: "fixed_corpus", node: process.version,
  tokenizer: { package: installed.name, version: installed.version, integrity: encoder.integrity },
  corpus_sha256: sha256(JSON.stringify(corpus)), encodings: names,
  generation: { model: null, latency_ms: null, compilation_rate: null, functional_accuracy: null,
    retries: null, input_tokens: null, output_tokens: null },
  totals, rows
};
const serialized = JSON.stringify(result, null, 2) + "\n";
if (process.argv.includes("--verify")) {
  const saved = JSON.parse(readFileSync(local("results.json"), "utf8"));
  // Different Node releases may reproduce exactly the same observations.
  assert.deepEqual({ ...saved, node: process.version }, result);
} else {
  writeFileSync(local("results.json"), serialized);
}
console.table(totals);
