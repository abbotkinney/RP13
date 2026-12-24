import { defineConfig } from '@graphql-mesh/compose-cli';
import { defineConfig as defineGatewayConfig } from '@graphql-hive/gateway';
import { loadOpenAPISubgraph } from '@omnigraph/openapi';

const endpoint =
  process.env.LWEB_BASE_URL ?? 'http://127.0.0.1:8099';

const operationHeaders = process.env.LWEB_API_TOKEN
  ? { authorization: `Bearer ${process.env.LWEB_API_TOKEN}` }
  : undefined;

export const composeConfig = defineConfig({
  subgraphs: [
    {
      sourceHandler: loadOpenAPISubgraph('lwebGateway', {
        source: './openapi/lweb-health.openapi.json',
        endpoint,
        operationHeaders,
      }),
    },
  ],
});

export const gatewayConfig = defineGatewayConfig({
  host: process.env.LWEB_GRAPHQL_HOST ?? '127.0.0.1',
  port: Number(process.env.LWEB_GRAPHQL_PORT ?? 4000),
  cors: {
    origin: process.env.LWEB_GRAPHQL_CORS_ORIGIN ?? 'http://127.0.0.1:8080',
  },
  maxTokens: 1000,
  maxDepth: 8,
  blockFieldSuggestions: true,
  rateLimiting: true,
});
