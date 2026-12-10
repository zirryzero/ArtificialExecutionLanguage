import { readFileSync } from "node:fs";
import { countTokens, getTokenizer } from "@anthropic-ai/tokenizer";

const input = JSON.parse(readFileSync(0, "utf8"));
const tokenizer = getTokenizer();
const utf8Decoder = new TextDecoder("utf-8");
const results = input.texts.map((text) => {
  const norm = text.normalize("NFKC");
  const encoded = tokenizer.encode(norm, "all");
  const decoded = utf8Decoder.decode(tokenizer.decode(encoded));
  return {
    tokens: countTokens(text),
    utf8_bytes: Buffer.byteLength(text, "utf8"),
    exact_roundtrip_after_nfkc: decoded === norm,
    exact_roundtrip_raw: decoded === text,
  };
});
process.stdout.write(JSON.stringify({ package: "@anthropic-ai/tokenizer", version: "0.0.4", results }));
