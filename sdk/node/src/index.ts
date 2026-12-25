import {
  LWebGraph,
  LWebGraphError,
  type DiscoveryInput,
  type DiscoveryResult,
  type GraphEventDelivery,
  type GraphQueryInput,
  type GraphQueryResult,
  type PublishInput,
  type PublishReceipt,
  type SubscriptionHandle,
  type SubscriptionInput,
} from "@lweb/graph";

export type HeaderProvider =
  | Record<string, string>
  | (() => Record<string, string> | Promise<Record<string, string>>);

export type LWebNodeOptions = {
  /** Base URL of the existing RPJ/LWeb HTTP gateway, e.g. http://127.0.0.1:8099. */
  baseUrl: string;
  /** Existing GraphQL endpoint. It is not inferred from the RPJ HTTP port. */
  graph?: {
    httpUrl: string;
    websocketUrl?: string;
  };
  headers?: HeaderProvider;
  fetchImpl?: typeof fetch;
};

export type LWebErrorCode =
  | "API_NOT_AVAILABLE"
  | "HTTP_ERROR"
  | "INVALID_RESPONSE"
  | "NOT_FOUND"
  | "CONFLICT"
  | "INVALID_ARGUMENT";

export class LWebNodeError extends Error {
  constructor(
    message: string,
    readonly code: LWebErrorCode | string,
    readonly status?: number,
    readonly details?: unknown,
  ) {
    super(message);
    this.name = "LWebNodeError";
  }
}

export type HealthSnapshot = {
  rpj: number;
  status: string;
  unix_s: number;
  anchor_crc32: string;
  resource_library: string;
  anycast_services: string[];
  [key: string]: unknown;
};

export type TopologyRecord = Record<string, unknown>;
export type TopologyPage = {
  schema_version: number;
  revision: number;
  nodes: TopologyRecord[];
  links: TopologyRecord[];
  observations: TopologyRecord[];
  mnp: Record<string, unknown>;
  nodes_total: number;
  links_total: number;
  observations_total: number;
  offset: number;
  limit: number;
  next_offset: number | null;
};
export type TopologySnapshot = Omit<TopologyPage, "offset" | "limit" | "next_offset"> & {
  pagesRead: number;
};

export type ResourceManifest = {
  canonical_name: string;
  rid: string;
  cid: string;
  revision: number;
  size: number;
  media_type: string;
  schema_id?: string | null;
  schema_version?: number | null;
  issued_at: number;
  expires_at?: number | null;
  expired: boolean;
  publisher: string;
  dependencies: string[];
  signature_present: boolean;
};
export type ResourcePage = {
  resources: ResourceManifest[];
  total: number;
  offset: number;
  limit: number;
  next_offset: number | null;
};

export type ApiReadiness = {
  client: "implemented" | "partial" | "unavailable";
  host: "not-probed" | "not-configured" | "not-exposed";
  operations: string[];
  note: string;
};
export type LWebNodeCapabilities = {
  contract: "lweb-node-sdk/0.1";
  apis: {
    connectivity: ApiReadiness;
    topology: ApiReadiness;
    graph: ApiReadiness;
    resources: ApiReadiness;
    assistance: ApiReadiness;
  };
};

type PageOptions = { offset?: number; limit?: number };
type SnapshotOptions = { pageSize?: number; maxPages?: number };

const MAX_PAGE = 500;
const MAX_OFFSET = 1_000_000;

function validatePage(options: PageOptions = {}): Required<PageOptions> {
  const offset = options.offset ?? 0;
  const limit = options.limit ?? 100;
  if (!Number.isInteger(offset) || offset < 0 || offset > MAX_OFFSET) {
    throw new LWebNodeError("offset must be an integer from 0 to 1000000", "INVALID_ARGUMENT");
  }
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_PAGE) {
    throw new LWebNodeError("limit must be an integer from 1 to 500", "INVALID_ARGUMENT");
  }
  return { offset, limit };
}

function assertObject<T>(value: unknown, label: string): T {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new LWebNodeError(`${label} response was not an object`, "INVALID_RESPONSE");
  }
  return value as T;
}

class ReadOnlyHttpClient {
  private readonly base: URL;
  private readonly fetcher: typeof fetch;

  constructor(
    baseUrl: string,
    private readonly headers?: HeaderProvider,
    fetchImpl?: typeof fetch,
  ) {
    try {
      this.base = new URL(baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`);
    } catch {
      throw new TypeError("baseUrl must be an absolute HTTP(S) URL");
    }
    if (this.base.protocol !== "http:" && this.base.protocol !== "https:") {
      throw new TypeError("baseUrl must use HTTP or HTTPS");
    }
    this.fetcher = fetchImpl ?? fetch;
  }

  private async currentHeaders(): Promise<Record<string, string>> {
    if (typeof this.headers === "function") return await this.headers();
    return this.headers ?? {};
  }

  async get<T>(path: string, query: Record<string, string | number | undefined> = {}): Promise<T> {
    const url = new URL(path.replace(/^\//, ""), this.base);
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined) url.searchParams.set(key, String(value));
    }
    const response = await this.fetcher(url, {
      method: "GET",
      headers: await this.currentHeaders(),
    });
    if (!response.ok) {
      const body = await response.text().catch(() => "");
      throw new LWebNodeError(
        `LWeb HTTP request failed: ${response.status}`,
        "HTTP_ERROR",
        response.status,
        body.slice(0, 2048),
      );
    }
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new LWebNodeError("LWeb HTTP response was not valid JSON", "INVALID_RESPONSE");
    }
    return assertObject<T>(body, path);
  }
}

export class LWebTopologyAPI {
  constructor(private readonly http: ReadOnlyHttpClient) {}

  async page(options: PageOptions = {}): Promise<TopologyPage> {
    const { offset, limit } = validatePage(options);
    const page = await this.http.get<TopologyPage>("v1/topology", { offset, limit });
    const totals = [page.nodes_total, page.links_total, page.observations_total];
    if (!Array.isArray(page.nodes) || !Array.isArray(page.links) ||
        !Array.isArray(page.observations) || !Number.isSafeInteger(page.schema_version) ||
        !Number.isSafeInteger(page.revision) ||
        !totals.every((value) => Number.isSafeInteger(value) && value >= 0) ||
        page.offset !== offset || page.limit !== limit ||
        page.nodes.length > limit || page.links.length > limit ||
        page.observations.length > limit ||
        !(page.next_offset === null ||
          (Number.isSafeInteger(page.next_offset) &&
            page.next_offset === offset + Math.max(page.nodes.length, page.links.length, page.observations.length) &&
            page.next_offset > offset && page.next_offset <= MAX_OFFSET))) {
      throw new LWebNodeError("Topology response does not match the documented page contract", "INVALID_RESPONSE");
    }
    return page;
  }

  /** Reads every page from the authoritative map endpoint; rejects mixed revisions. */
  async snapshot(options: SnapshotOptions = {}): Promise<TopologySnapshot> {
    const pageSize = options.pageSize ?? MAX_PAGE;
    const maxPages = options.maxPages ?? 2000;
    validatePage({ offset: 0, limit: pageSize });
    if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 2000) {
      throw new LWebNodeError("maxPages must be between 1 and 2000", "INVALID_ARGUMENT");
    }
    const first = await this.page({ offset: 0, limit: pageSize });
    const result: TopologySnapshot = {
      schema_version: first.schema_version,
      revision: first.revision,
      nodes: [...first.nodes],
      links: [...first.links],
      observations: [...first.observations],
      mnp: first.mnp,
      nodes_total: first.nodes_total,
      links_total: first.links_total,
      observations_total: first.observations_total,
      pagesRead: 1,
    };
    let next = first.next_offset;
    while (next !== null) {
      if (result.pagesRead >= maxPages) {
        throw new LWebNodeError("Topology pagination exceeded maxPages", "INVALID_RESPONSE");
      }
      const page = await this.page({ offset: next, limit: pageSize });
      if (page.revision !== result.revision) {
        throw new LWebNodeError(
          "Topology changed while pages were being read; retry the snapshot",
          "CONFLICT",
        );
      }
      result.nodes.push(...page.nodes);
      result.links.push(...page.links);
      result.observations.push(...page.observations);
      result.pagesRead += 1;
      next = page.next_offset;
    }
    if (result.nodes.length !== result.nodes_total ||
        result.links.length !== result.links_total ||
        result.observations.length !== result.observations_total) {
      throw new LWebNodeError("Topology page totals did not match the assembled snapshot", "INVALID_RESPONSE");
    }
    return result;
  }
}

export class LWebResourceAPI {
  constructor(private readonly http: ReadOnlyHttpClient) {}

  async page(options: PageOptions = {}): Promise<ResourcePage> {
    const { offset, limit } = validatePage(options);
    const page = await this.http.get<ResourcePage>("v1/resources", { offset, limit });
    if (!Array.isArray(page.resources) ||
        !Number.isSafeInteger(page.total) || page.total < 0 ||
        page.offset !== offset || page.limit !== limit ||
        page.resources.length > limit ||
        !(page.next_offset === null ||
          (Number.isSafeInteger(page.next_offset) &&
            page.next_offset === offset + page.resources.length &&
            page.next_offset > offset && page.next_offset <= MAX_OFFSET))) {
      throw new LWebNodeError("Resource response does not match the documented page contract", "INVALID_RESPONSE");
    }
    return page;
  }

  async listAll(options: SnapshotOptions = {}): Promise<ResourceManifest[]> {
    const pageSize = options.pageSize ?? MAX_PAGE;
    const maxPages = options.maxPages ?? 2000;
    validatePage({ offset: 0, limit: pageSize });
    if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 2000) {
      throw new LWebNodeError("maxPages must be between 1 and 2000", "INVALID_ARGUMENT");
    }
    const first = await this.page({ offset: 0, limit: pageSize });
    const resources = [...first.resources];
    let next = first.next_offset;
    let pages = 1;
    while (next !== null) {
      if (pages >= maxPages) {
        throw new LWebNodeError("Resource pagination exceeded maxPages", "INVALID_RESPONSE");
      }
      const page = await this.page({ offset: next, limit: pageSize });
      resources.push(...page.resources);
      pages += 1;
      next = page.next_offset;
    }
    if (resources.length !== first.total) {
      throw new LWebNodeError("Resource page totals did not match the assembled list", "INVALID_RESPONSE");
    }
    return resources;
  }

  async getManifest(canonicalName: string): Promise<ResourceManifest> {
    if (!canonicalName || !canonicalName.startsWith("lweb://")) {
      throw new LWebNodeError("canonicalName must be a canonical lweb:// name", "INVALID_ARGUMENT");
    }
    const manifests = await this.listAll();
    const found = manifests.find((manifest) => manifest.canonical_name === canonicalName);
    if (!found) throw new LWebNodeError("Resource manifest not found", "NOT_FOUND");
    return found;
  }

  /** Metadata lookup only. This host endpoint does not expose resource-body fetching. */
  async resolve(canonicalName: string): Promise<ResourceManifest> {
    return this.getManifest(canonicalName);
  }

  async fetchContent(_canonicalName: string): Promise<never> {
    throw new LWebNodeError(
      "Resource content fetch is not exposed by the current host HTTP contract",
      "API_NOT_AVAILABLE",
    );
  }
}

type LWebGraphClientOptions = {
  httpUrl?: string;
  websocketUrl?: string;
  headers?: HeaderProvider;
  fetchImpl?: typeof fetch;
};

export class LWebGraphAPI {
  private readonly client?: LWebGraph;

  constructor(options?: LWebGraphClientOptions) {
    if (options?.httpUrl) {
      this.client = new LWebGraph({
        httpUrl: options.httpUrl,
        ...(options.websocketUrl ? { websocketUrl: options.websocketUrl } : {}),
        ...(options.headers ? { headers: options.headers } : {}),
        ...(options.fetchImpl ? { fetchImpl: options.fetchImpl } : {}),
      });
    }
  }

  private requireClient(): LWebGraph {
    if (!this.client) {
      throw new LWebNodeError("Graph endpoint was not configured for this node client", "API_NOT_AVAILABLE");
    }
    return this.client;
  }

  async publish(input: PublishInput): Promise<PublishReceipt> {
    return this.requireClient().publish(input);
  }
  async query(input: GraphQueryInput): Promise<GraphQueryResult> {
    return this.requireClient().query(input);
  }
  async discover(input: DiscoveryInput = {}): Promise<DiscoveryResult> {
    return this.requireClient().discover(input);
  }
  async subscribe(
    input: SubscriptionInput,
    onDelivery: (delivery: GraphEventDelivery) => void,
    onError?: (error: unknown) => void,
    after?: string,
  ): Promise<SubscriptionHandle> {
    return this.requireClient().subscribe(input, onDelivery, onError, after);
  }
  async close(): Promise<void> { await this.client?.close(); }
}

export class LWebConnectivityAPI {
  status(): Promise<never> { return this.unavailable(); }
  listLinks(): Promise<never> { return this.unavailable(); }
  openLink(_input: unknown): Promise<never> { return this.unavailable(); }
  closeLink(_linkRef: string): Promise<never> { return this.unavailable(); }
  probePeer(_peerRef: string): Promise<never> { return this.unavailable(); }
  private unavailable(): Promise<never> {
    return Promise.reject(new LWebNodeError(
      "Connectivity control is not exposed as a host API yet; the MNPO and WireGuard transports are separate opt-in implementations",
      "API_NOT_AVAILABLE",
    ));
  }
}

export class LWebAssistanceAPI {
  request(_input: unknown): Promise<never> { return this.unavailable(); }
  findHelpers(_requestRef: string): Promise<never> { return this.unavailable(); }
  offer(_requestRef: string, _input: unknown): Promise<never> { return this.unavailable(); }
  accept(_requestRef: string, _offerRef: string): Promise<never> { return this.unavailable(); }
  get(_requestRef: string): Promise<never> { return this.unavailable(); }
  reportProgress(_requestRef: string, _update: unknown): Promise<never> { return this.unavailable(); }
  complete(_requestRef: string, _result: unknown): Promise<never> { return this.unavailable(); }
  verify(_requestRef: string, _verification: unknown): Promise<never> { return this.unavailable(); }
  cancel(_requestRef: string, _reason?: string): Promise<never> { return this.unavailable(); }
  private unavailable(): Promise<never> {
    return Promise.reject(new LWebNodeError(
      "Assistance service is specified but not implemented by the current host",
      "API_NOT_AVAILABLE",
    ));
  }
}

export class LWebNode {
  readonly topology: LWebTopologyAPI;
  readonly resources: LWebResourceAPI;
  readonly graph: LWebGraphAPI;
  readonly connectivity = new LWebConnectivityAPI();
  readonly assistance = new LWebAssistanceAPI();
  private readonly http: ReadOnlyHttpClient;
  private readonly graphEndpointConfigured: boolean;
  private readonly graphWebsocketConfigured: boolean;

  private constructor(options: LWebNodeOptions) {
    if (!options.baseUrl) throw new TypeError("baseUrl is required");
    this.http = new ReadOnlyHttpClient(options.baseUrl, options.headers, options.fetchImpl);
    this.graphEndpointConfigured = Boolean(options.graph?.httpUrl);
    this.graphWebsocketConfigured = Boolean(options.graph?.websocketUrl);
    this.topology = new LWebTopologyAPI(this.http);
    this.resources = new LWebResourceAPI(this.http);
    this.graph = new LWebGraphAPI({
      ...(options.graph ?? {}),
      ...(options.headers ? { headers: options.headers } : {}),
      ...(options.fetchImpl ? { fetchImpl: options.fetchImpl } : {}),
    });
  }

  static connect(options: LWebNodeOptions): LWebNode {
    return new LWebNode(options);
  }

  async health(): Promise<HealthSnapshot> {
    return this.http.get<HealthSnapshot>("v1/health");
  }

  capabilities(): LWebNodeCapabilities {
    return {
      contract: "lweb-node-sdk/0.1",
      apis: {
        connectivity: {
          client: "unavailable", host: "not-exposed", operations: [],
          note: "Transport implementations exist, but no unified Connectivity host API is exposed.",
        },
        topology: {
          client: "implemented", host: "not-probed", operations: ["page", "snapshot"],
          note: "Uses the existing read-only /v1/topology map endpoint.",
        },
        graph: {
          client: "implemented", host: this.graphConfigured() ? "not-probed" : "not-configured",
          operations: this.graphConfigured()
            ? (this.graphWebsocketConfigured
              ? ["publish", "query", "discover", "subscribe"]
              : ["publish", "query", "discover"])
            : [],
          note: "Reuses the existing @lweb/graph client; configure its GraphQL HTTP endpoint and optional WebSocket endpoint.",
        },
        resources: {
          client: "partial", host: "not-probed", operations: ["page", "listAll", "getManifest", "resolve"],
          note: "Uses the existing read-only manifest metadata endpoint; resource-body fetch and peer sync are not exposed.",
        },
        assistance: {
          client: "unavailable", host: "not-exposed", operations: [],
          note: "The Assistance API is specified but has no host implementation yet.",
        },
      },
    };
  }

  private graphConfigured(): boolean {
    return this.graphEndpointConfigured;
  }

  async close(): Promise<void> {
    await this.graph.close();
  }
}

export {
  LWebGraphError,
  type DiscoveryInput,
  type DiscoveryResult,
  type GraphEventDelivery,
  type GraphQueryInput,
  type GraphQueryResult,
  type PublishInput,
  type PublishReceipt,
  type SubscriptionHandle,
  type SubscriptionInput,
};
