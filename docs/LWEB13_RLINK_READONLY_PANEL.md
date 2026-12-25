# LWeb13 public R-LINK summary panel

The RP13 and LoRa browser pages expose the same optional, read-only public summary panel. It accepts only the `rlink-public-summary/1` schema with the `aggregate-only` privacy marker.

## Public fields

- Total and online gateway counts.
- Observed-node count (count only; no identities).
- Aggregate traffic totals over 1, 5, and 60 minutes.
- Generation timestamp.

The browser deliberately displays enrollment, supervisor leases, radio authorization, and live events as private. It does not render individual node inventory, coordinates, route details, spectrum observations, channel details, or event payloads.

## Request boundary

- One user-initiated HTTPS (or loopback HTTP for development) GET to `/api/v1/snapshot`.
- Credentials are omitted, redirects are rejected, and responses are not cached.
- The response is validated against a strict top-level allowlist. Unexpected fields, per-node data, invalid counts, or unapproved traffic metric names cause the panel to reject the response.
- No SSE/EventSource connection is opened. The public panel does not request `/api/v1/events`.
- No RP13 frames are sent by the panel; it is separate from the local RP13 WebSocket.

The default API base is `/rlink`, intended for an explicitly configured same-origin reverse proxy. The API base can be changed to an HTTPS endpoint or loopback development endpoint. Do not put credentials, query strings, or fragments in the base URL.

## Privacy and trust boundary

This panel is an aggregate display, not an enrollment or authorization interface. An observed node is not an enrolled node; a supervisor lease is not radio authorization. The panel does not make those determinations and does not expose private records.

No private inventory or event-feed implementation is included here. Any future private R-LINK panel must be integrated into this repository with a server-side authenticated proxy; bearer credentials must never be exposed to browser JavaScript. A public aggregate response is not proof of physical gateway, radio, or peer identity.

## Verification

Run:

```sh
node --test tests-js/rlink-public-summary.test.mjs
```

These tests validate response-shape rejection and the browser request boundary. They do not validate a live R-LINK server or physical radio behavior.
