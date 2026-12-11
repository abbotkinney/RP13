# LWeb13 public R-LINK summary panel

The R-LINK panel embedded in the RP13/LWeb13 prototype is deliberately a
**public aggregate-only view**. It uses only unauthenticated GET
`/api/v1/snapshot` and accepts only the `rlink-public-summary/1` schema.

Public fields are limited to:
- total and online gateway counts;
- observed-node count (a count only, not identities);
- aggregate traffic totals over 1, 5 and 60 minutes;
- generation timestamp and the `aggregate-only` privacy marker.

The public panel does not display individual node inventory, enrollment,
authorization, Supervisor leases, RTile coordinates, route details, spectrum
observations, channel details, or event payloads. It does not open the SSE
endpoint: `/api/v1/events` requires private room authorization.

The detailed inventory and live event feed belong in the separate LWeb private
R-LINK panel. That panel uses the server-side authenticated proxy and never
exposes the collector bearer token to browser JavaScript. See
`abbotkinney/lweb` PR #5 and its `docs/LWEB13-RLINK-READONLY-PANEL.md`.

Both public and private panels are read-only. Neither sends RP13 frames,
enrolls nodes, transmits radio messages, configures radios, or scans frequencies.
A gateway-reported observation is not proof of enrollment or authorization.
