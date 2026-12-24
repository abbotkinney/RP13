import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { buildSchema } from "graphql";

test("LWeb Graph API schema is valid GraphQL SDL", async () => {
  const schemaText = await readFile(
    new URL("../../../lweb_graph/schema.graphql", import.meta.url),
    "utf8",
  );
  assert.doesNotThrow(() => buildSchema(schemaText));
});
