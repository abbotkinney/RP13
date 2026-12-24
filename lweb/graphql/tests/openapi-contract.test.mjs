import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const specUrl = new URL('../openapi/lweb-health.openapi.json', import.meta.url);

test('Mesh OpenAPI contract exposes only read-only LWeb query surfaces', async () => {
  const spec = JSON.parse(await readFile(specUrl, 'utf8'));
  assert.equal(spec.openapi, '3.0.3');
  assert.equal(spec.servers[0].url, 'http://127.0.0.1:8099');
  for (const [path, operationId] of [
    ['/v1/health', 'getLwebHealth'],
    ['/v1/topology', 'getLwebTopology'],
    ['/v1/resources', 'listLwebResources'],
  ]) {
    assert.equal(spec.paths[path]?.get?.operationId, operationId);
    assert.ok(!spec.paths[path]?.post, `${path} must remain read-only`);
  }
  const topology = spec.paths['/v1/topology'].get.responses['200'].content['application/json'].schema;
  for (const field of ['nodes', 'links', 'observations', 'mnp', 'revision', 'next_offset']) {
    assert.ok(topology.required.includes(field), `topology schema missing ${field}`);
  }
  const resources = spec.paths['/v1/resources'].get.responses['200'].content['application/json'].schema;
  assert.ok(resources.required.includes('resources'));
  const item = resources.properties.resources.items;
  for (const field of ['canonical_name', 'rid', 'cid', 'revision', 'publisher', 'signature_present']) {
    assert.ok(item.required.includes(field), `resource schema missing ${field}`);
  }
});
