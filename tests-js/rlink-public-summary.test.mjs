import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

test("LWeb13 embedded R-LINK panel accepts only aggregate public schema",()=>{
 const html=readFileSync(new URL("../lweb13.html",import.meta.url),"utf8");
 assert.match(html,/rlink-public-summary\/1/);
 assert.match(html,/aggregate-only/);
 assert.match(html,/Individual node inventory is private/);
 assert.doesNotMatch(html,/new EventSource\(/);
 assert.doesNotMatch(html,/\/api\/v1\/events/);
});

test("legacy LoRa page R-LINK panel is aggregate-only and does not open SSE",()=>{
 const html=readFileSync(new URL("../lora_web.html",import.meta.url),"utf8");
 assert.match(html,/rlink-public-summary\/1/);
 assert.match(html,/aggregate-only/);
 assert.match(html,/Public aggregate mode does not expose live events/);
 assert.doesNotMatch(html,/new EventSource\(/);
 assert.doesNotMatch(html,/\/api\/v1\/events/);
});
