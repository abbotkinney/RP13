import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("root receiver inline module parses after imports are resolved by the browser", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const match = html.match(/<script type="module">([\\s\\S]*?)<\\/script>/);
  assert.ok(match, "index.html must contain its receiver module");
  const body = match[1].replace(/^import\\s+.*?;\\s*$/gm, "");
  assert.doesNotThrow(() => new Function("return (async () => {\\n" + body + "\\n})"));
});
