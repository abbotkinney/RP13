# @lweb/graph

TypeScript client for the LWeb Graph API.

## Install

From this repository:

```sh
cd sdk/typescript
npm install
npm run build
npm test
```

## Connect

```ts
import { LWebGraph } from "@lweb/graph";

const graph = new LWebGraph({
  httpUrl: "https://gateway.example/graphql",
  websocketUrl: "wss://gateway.example/graphql",
  headers: () => ({ authorization: `Bearer ${getAccessToken()}` }),
});

const result = await graph.query({
  topic: { namespace: "home", name: "sensors" },
  limit: 50,
});

const subscription = await graph.subscribe(
  {
    topic: { namespace: "home", name: "sensors" },
    history: "AVAILABLE",
  },
  (delivery) => {
    if (delivery.phase === "HISTORY_COMPLETE") {
      console.log("Available history finished; live delivery follows.");
    }
    if (delivery.event) {
      console.log(delivery.event.kind, delivery.event.payload);
    }
  },
  (error) => console.error(error),
);

// When finished:
await subscription.close();
await graph.close();
```

Payloads and signatures use unpadded base64url strings at the GraphQL JSON boundary. The SDK does not create publisher signatures or decide topic permissions; callers must supply a valid proof and the gateway enforces its configured trust policy.

The SDK requires a GraphQL HTTP endpoint. Subscriptions additionally require a GraphQL WebSocket endpoint using the `graphql-transport-ws` protocol. This package is a client; it does not implement the server, GossipSub, peer discovery, or RP13 transport adapters.
