# LWeb topology is the router

The topology graph is the shared operational model. The map renders it; path
selection traverses it. There is no independent map-routing graph.

## Evidence grades

| Grade | Meaning | Initial confidence | Half-life |
|---|---|---:|---:|
| A | Direct live observation | 1.00 | 5 minutes |
| B | Direct recent observation | 0.90 | 1 hour |
| C | Identified peer report | 0.70 | 6 hours |
| D | Strong inference (known radio parameters) | 0.42 | 24 hours |
| E | Weak inference (assumed parameters / range heuristic) | 0.20 | 6 hours |

Confidence decays exponentially from the observation timestamp. Rendering opacity
is derived from that confidence. Links below the stale threshold remain in the
snapshot for provenance but are excluded from path selection. Route cost includes
distance, hop cost, and a penalty for weak or decayed evidence. Thus the same
relationship controls what is drawn and what can be selected as a route. Directed observations (such as a packet heard by an APRS iGate) are traversable only in their recorded direction; inferred radio-range edges are explicitly bidirectional assumptions.

These grades describe evidence quality, not cryptographic identity or authorization.
An externally reported node remains an external observation. It does not become an
RP13 participant, a trusted peer, or an authorized relay.

## Regional crawl

socal_crawl.py is a receive-only adapter for public Meshtastic, MeshCore, APRS-IS
and NOAA Weather Radio information. Personal devices remain coarsened/unnamed as
the source collector specifies. The crawl writes data/socal.json and generates
offline-map.html by embedding the snapshot and the topology engine into one
self-contained HTML file. The offline map has no CDN, tile server, font, or runtime
network dependency; its base is a vector topology view rather than a downloaded
street map.

GitHub Actions runs the crawl every six hours and on manual dispatch. It validates
the evidence grades and generated bundle, then commits only the refreshed snapshot
and offline page when their contents change.

## Local use

    python lweb/map/socal_crawl.py lweb/map/data/socal.json 20

Open lweb/map/offline-map.html locally or serve the repository directory. It works
without internet after the file has been generated. A crawl itself requires internet.

## Integration contract

- RP13 observations enter through the existing canonical engine and map runtime.
- External crawlers enter as explicitly sourced observations.
- MNP remains its own capability/hydration protocol and is not parsed as RP13.
- Resource reachability and transport reachability are represented as graph edges
  with their own provenance and evidence; visualization does not grant authority.
- BlueBox's regional observations can coexist with local RP13 nodes in one topology.
