import { defineConfig } from '@graphql-mesh/compose-cli';
import { loadOpenAPISubgraph } from '@omnigraph/openapi';

const endpoint =
  process.env.LWEB_BASE_URL ?? 'http://127.0.0.1:8099';

export const composeConfig = defineConfig({
  subgraphs: [
    {
      sourceHandler: loadOpenAPISubgraph('lwebGateway', {
        source: './openapi/lweb-health.openapi.json',
        endpoint,
      }),
    },
  ],
});
