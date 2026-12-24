import { createClient, type Client } from "graphql-ws";

export type TopicRef = { namespace: string; name: string };
export type PublisherProof = {
  participant: string;
  credentialRef: string;
  keyId: string;
  signature: string; // unpadded base64url
};
export type PublishInput = {
  topic: TopicRef;
  kind: string;
  payload: string; // unpadded base64url
  contentType: string;
  createdAt: string;
  expiresAt?: string | null;
  publisher: string;
  proof: PublisherProof;
};
export type PublishReceipt = {
  status: "ACCEPTED_LOCAL" | "ACCEPTED_BY_PEER" | "REJECTED";
  evaluatedAt: string;
  peerReceiptCount: number;
  rejectionCode?: string | null;
  detail?: string | null;
};
export type GraphEvent = {
  topic: TopicRef;
  kind: string;
  payload: string;
  contentType: string;
  createdAt: string;
  expiresAt?: string | null;
  publisher: string;
  proof: PublisherProof;
};
export type GraphQueryInput = {
  topic: TopicRef;
  kinds?: string[];
  after?: string | null;
  limit?: number;
};
export type GraphQueryResult = {
  events: GraphEvent[];
  nextCursor?: string | null;
  historyComplete: boolean;
  partialReasons: string[];
};
export type DiscoveryInput = {
  topic?: TopicRef | null;
  namespace?: string | null;
  limit?: number;
};
export type GraphPeer = {
  peerId: string;
  transports: string[];
  capabilities: string[];
  reachability: Array<{
    targetPeerId: string;
    direction: "FORWARD" | "REVERSE" | "BIDIRECTIONAL" | "UNKNOWN";
    transport: string;
    observedAt: string;
    expiresAt?: string | null;
  }>;
  lastSeen?: string | null;
  verification: string;
  authorization: string;
};
export type DiscoveryResult = {
  peers: GraphPeer[];
  complete: boolean;
  partialReasons: string[];
};
export type TopologySnapshot = {
  nodes: Array<{
    peerId: string;
    transports: string[];
    lastSeen?: string | null;
    verification: string;
    authorization: string;
  }>;
  links: Array<{
    fromPeerId: string;
    toPeerId: string;
    direction: "FORWARD" | "REVERSE" | "BIDIRECTIONAL" | "UNKNOWN";
    transport: string;
    observedAt: string;
    expiresAt?: string | null;
  }>;
  observedAt: string;
  complete: boolean;
  partialReasons: string[];
};
export type SubscriptionInput = {
  topic: TopicRef;
  kinds?: string[];
  history?: "NONE" | "AVAILABLE";
  after?: string | null;
};
export type GraphEventDelivery = {
  phase: "HISTORY" | "LIVE" | "HISTORY_COMPLETE" | "CLOSED";
  event?: GraphEvent | null;
  cursor?: string | null;
  detail?: string | null;
};

export class LWebGraphError extends Error {
  constructor(
    message: string,
    readonly code?: string,
    readonly graphQLErrors?: readonly unknown[],
  ) {
    super(message);
    this.name = "LWebGraphError";
  }
}

type GraphQLResponse<T> = { data?: T; errors?: Array<{ message: string; extensions?: { code?: string } }> };
type GraphSocket = Client;

export type LWebGraphOptions = {
  httpUrl: string;
  websocketUrl?: string;
  headers?: Record<string, string> | (() => Record<string, string> | Promise<Record<string, string>>);
  fetchImpl?: typeof fetch;
  webSocketImpl?: typeof WebSocket;
};

const PUBLISH = `mutation LWebGraphPublish($input: PublishInput!) {
  publish(input: $input) {
    status evaluatedAt peerReceiptCount rejectionCode detail
  }
}`;
const QUERY = `query LWebGraphQuery($input: GraphQueryInput!) {
  graphQuery(input: $input) {
    events { topic { namespace name } kind payload contentType createdAt expiresAt publisher
      proof { participant credentialRef keyId signature } }
    nextCursor historyComplete partialReasons
  }
}`;
const DISCOVER = `query LWebGraphDiscover($input: DiscoveryInput!) {
  discover(input: $input) {
    peers { peerId transports capabilities lastSeen verification authorization
      reachability { targetPeerId direction transport observedAt expiresAt } }
    complete partialReasons
  }
}`;
const TOPOLOGY = `query LWebGraphTopology($input: TopologyInput) {
  topology(input: $input) {
    nodes { peerId transports lastSeen verification authorization }
    links { fromPeerId toPeerId direction transport observedAt expiresAt }
    observedAt complete partialReasons
  }
}`;
const OPEN_SUBSCRIPTION = `mutation LWebGraphOpenSubscription($input: SubscriptionInput!) {
  openSubscription(input: $input) { subscriptionId initialCursor historyRequested }
}`;
const CLOSE_SUBSCRIPTION = `mutation LWebGraphCloseSubscription($subscriptionId: ID!) {
  closeSubscription(subscriptionId: $subscriptionId) { closed }
}`;
const EVENTS = `subscription LWebGraphEvents($subscriptionId: ID!, $after: GraphCursor) {
  graphEvents(subscriptionId: $subscriptionId, after: $after) {
    phase cursor detail
    event { topic { namespace name } kind payload contentType createdAt expiresAt publisher
      proof { participant credentialRef keyId signature } }
  }
}`;

export type SubscriptionHandle = {
  subscriptionId: string;
  close(): Promise<void>;
};

export class LWebGraph {
  private readonly fetcher: typeof fetch;
  private socket?: GraphSocket;\n  private readonly subscriptions = new Map<string, () => Promise<void>>();

  constructor(private readonly options: LWebGraphOptions) {
    if (!options.httpUrl) throw new TypeError("httpUrl is required");
    this.fetcher = options.fetchImpl ?? fetch;
  }

  private async currentHeaders(): Promise<Record<string, string>> {
    const value = this.options.headers;
    return typeof value === "function" ? await value() : (value ?? {});
  }

  private async request<T>(query: string, variables: Record<string, unknown>): Promise<T> {
    const headers = await this.currentHeaders();
    const response = await this.fetcher(this.options.httpUrl, {
      method: "POST",
      headers: { "content-type": "application/json", ...headers },
      body: JSON.stringify({ query, variables }),
    });
    if (!response.ok) {
      throw new LWebGraphError(`GraphQL HTTP request failed: ${response.status}`, "HTTP_ERROR");
    }
    const body = await response.json() as GraphQLResponse<T>;
    if (body.errors?.length) {
      const first = body.errors[0];
      throw new LWebGraphError(first?.message ?? "GraphQL operation failed",
        first?.extensions?.code, body.errors);
    }
    if (!body.data) throw new LWebGraphError("GraphQL response contained no data", "EMPTY_RESPONSE");
    return body.data;
  }

  async publish(input: PublishInput): Promise<PublishReceipt> {
    const data = await this.request<{ publish: PublishReceipt }>(PUBLISH, { input });
    return data.publish;
  }

  async query(input: GraphQueryInput): Promise<GraphQueryResult> {
    const data = await this.request<{ graphQuery: GraphQueryResult }>(QUERY, { input });
    return data.graphQuery;
  }

  async discover(input: DiscoveryInput = {}): Promise<DiscoveryResult> {
    const data = await this.request<{ discover: DiscoveryResult }>(DISCOVER, { input });
    return data.discover;
  }

  async topology(input: { namespace?: string; includeExpired?: boolean } = {}): Promise<TopologySnapshot> {
    const data = await this.request<{ topology: TopologySnapshot }>(TOPOLOGY, { input });
    return data.topology;
  }

  async subscribe(
    input: SubscriptionInput,
    onDelivery: (delivery: GraphEventDelivery) => void,
    onError?: (error: unknown) => void,
    after?: string,
  ): Promise<SubscriptionHandle> {
    if (!this.options.websocketUrl) throw new TypeError("websocketUrl is required for subscriptions");
    const opened = await this.request<{
      openSubscription: { subscriptionId: string; initialCursor?: string | null };
    }>(OPEN_SUBSCRIPTION, { input });
    const subscriptionId = opened.openSubscription.subscriptionId;
    const headers = await this.currentHeaders();
    let socket: GraphSocket | undefined;
    try {
      socket = createClient({
        url: this.options.websocketUrl,
        ...(this.options.webSocketImpl ? { webSocketImpl: this.options.webSocketImpl } : {}),
        connectionParams: headers,
        lazy: true,
        retryAttempts: 5,
      });
      this.socket = socket;
      let disposed = false;
      const dispose = socket.subscribe(
        { query: EVENTS, variables: { subscriptionId, after: after ?? opened.openSubscription.initialCursor ?? null } },
        {
          next: (result) => {
            const payload = result.data as { graphEvents?: GraphEventDelivery } | undefined;
            if (payload?.graphEvents) onDelivery(payload.graphEvents);
            if (result.errors?.length) onError?.(result.errors[0]);
          },
          error: (error) => onError?.(error),
          complete: () => undefined,
        },
      );
      const close = async () => {
        if (disposed) return;
        disposed = true;
        dispose();
        socket?.dispose();
        if (this.socket === socket) this.socket = undefined;
        this.subscriptions.delete(subscriptionId);
        await this.request<{ closeSubscription: { closed: boolean } }>(
          CLOSE_SUBSCRIPTION, { subscriptionId });
      };
      this.subscriptions.set(subscriptionId, close);
      return { subscriptionId, close };
    } catch (error) {
      socket?.dispose();
      await this.request<{ closeSubscription: { closed: boolean } }>(
        CLOSE_SUBSCRIPTION, { subscriptionId }).catch(() => undefined);
      throw error;
    }
  }

  async close(): Promise<void> {
    const active = [...this.subscriptions.values()];
    const results = await Promise.allSettled(active.map((closeSubscription) => closeSubscription()));
    this.socket?.dispose();
    this.socket = undefined;
    const failure = results.find((result) => result.status === "rejected");
    if (failure?.status === "rejected") throw failure.reason;
  }
}
