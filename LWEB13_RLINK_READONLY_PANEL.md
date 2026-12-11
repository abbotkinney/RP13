# LWeb13 read-only R-LINK panel

The panel is an independent HTTP client layered beside the unchanged 13-byte
RP13 v1 WebSocket. It never sends RP13 frames and exposes no R-LINK write,
enrollment, transmit, radio configuration or admin action.

Configure the API base in the panel. The default is `/rlink`, intended for a
same-origin reverse proxy mapping to the R-LINK collector. The collector must
be served over HTTPS in production. A different origin requires explicit
CORS policy at the collector/reverse proxy; the browser does not send
credentials. The panel uses only GET `/api/v1/snapshot` and GET
`/api/v1/events` (SSE).

The snapshot displays gateway online state, node inventory, RTile summary and
transport telemetry. Node states are intentionally distinct:
- OBSERVED: a gateway reported hearing/seeing the node.
- ENROLLED: a separate authenticated enrollment record exists.
- AUTHORIZED: a valid scoped grant has been issued and is currently accepted.

The R-LINK collector's gateway event ingest marks every remotely reported node
as OBSERVED, `enrolled=false`, `qualified=false`, `authorized=false`.
A gateway token authenticates the gateway only; it does not enroll its peers.

The panel does not send, subscribe-to-radio, or scan frequencies. The SSE
stream is a read-only feed of gateway-reported events.

The same read-only R-LINK summary is embedded in the legacy `lora_web.html`
index so the LoRa index link also exposes the live R-LINK view. Both pages use
the same-origin `/rlink` proxy convention and only GET snapshot/SSE endpoints.

The authorized count intentionally remains zero until a separately verified
Phonecian Supervisor lease/grant view is connected. A gateway's signed event
report proves which gateway reported an observation; it does not authorize the
reported node. No node-provided or gateway-provided `authorized=true` claim is
accepted by the collector.

When the optional Phonecian Supervisor read-only view is configured, the panel
also shows Supervisor-leased worker nodes. That label is not radio authority:
the feed explicitly reports `identity_verified:false` and
`radio_privileges_enabled:false`. Radio-authorized count remains zero while
R-LINK security gates are closed. Without the server-side Supervisor read
token, the feed status is `not_configured`; the browser never receives that
token.
