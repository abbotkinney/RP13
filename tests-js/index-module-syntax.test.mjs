import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("root receiver inline module parses after imports are resolved by the browser", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const match = html.match(/<script type="module">([\s\S]*?)<\/script>/);
  assert.ok(match, "index.html must contain its receiver module");
  const body = match[1].replace(/^import\s+.*?;\s*$/gm, "");
  assert.doesNotThrow(() => new Function("return (async () => {\n" + body + "\n})"));
});

test("CPU fallback keeps the anchor grid and never reapplies already-mirrored XOR frames", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const fallback = html.match(/function drawFallbackMap\(\)\s*\{([\s\S]*?)\n\}/);
  assert.ok(fallback, "CPU fallback map renderer must exist");
  assert.match(fallback[1], /cfg\.table/);
  assert.match(fallback[1], /cpuPeers/);
  assert.match(fallback[1], /map2d\.stroke\(\)/);
  assert.doesNotMatch(html, /for\s*\(const frame of batch\)\s*if\s*\(\(frame\[0\]>>>4\)===3\)\s*\{\s*try\s*\{\s*applyXORCPU/);
});
