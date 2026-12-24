import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const specUrl = new URL('../openapi/lweb-health.openapi.json', import.meta.url);

test('Mesh OpenAPI contract targets the existing RP13/LWeb health endpoint', async () => {
  const spec = JSON.parse(await readFile(specUrl, 'utf8'));

  assert.equal(spec.openapi, '3.0.3');
  assert.equal(spec.servers[0].url, 'http://127.0.0.1:8099');
  assert.ok(spec.paths['/v1/health']?.get);
  assert.equal(spec.paths['/v1/health'].get.operationId, 'getLwebHealth');

  const schema =
    spec.paths['/v1/health'].get.responses['200'].content['application/json'].schema;
  for (const field of [
    'rpj',
    'status',
    'unix_s',
    'anchor_crc32',
    'resource_library',
    'anycast_services',
  ]) {
    assert.ok(schema.required.includes(field), `missing required health field: ${field}`);
    assert.ok(schema.properties[field], `missing health property: ${field}`);
  }
});
