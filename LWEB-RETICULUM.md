# LWeb Reticulum transport adapter

**Status:** optional first integration slice; RP13 and the LWeb Resource Engine remain unchanged.

## Purpose

\`lweb_reticulum_adapter.py\` connects the existing \`LWebResourceEngine\` to the
Reticulum Network Stack (RNS) without replacing any LWeb protocol or runtime
component. It uses Reticulum's \`Destination\`, encrypted \`Link\`, and reliable
\`Resource\` APIs as an optional transport.

The adapter is not a second resource manager. LWeb continues to own canonical
resource names, RIDs, CIDs, revisions, media types, schemas, publisher policy,
and local publication. Reticulum only moves the resource body and its compact
binary metadata between hosts.

## Unchanged foundations

- RP13 v1 remains exactly 13 bytes; no opcode or field changes.
- \`UnifiedRP13Engine\` remains the RP13 admission/state authority.
- \`LWebResourceEngine\` remains the canonical resource registry and resolver.
- \`LWebMapRuntime\` remains the topology projection and is not duplicated.
- CDF remains available for stateless packet transports, including SX1262.
- Existing UDP, WebSocket, USB, serial, audio-FSK, and CDF paths are not removed.

Reticulum is an additional transport adapter, not a prerequisite for an LWeb
host. An LWeb faction can operate without Reticulum, and an RNS-enabled faction
can use its configured RNS interfaces (LoRa/RNode, TCP, UDP, serial/KISS, or
other supported/custom interfaces).

## Transfer path

1. A resource is published through the existing LWeb Resource Engine.
2. The sender resolves the resource locally under normal LWeb verification and
   size policy.
3. The adapter passes the resource body to \`RNS.Resource\` over an established
   encrypted \`RNS.Link\`.
4. A compact MessagePack metadata map accompanies the body. It contains the
   canonical LWeb name, RID, revision, CID, byte size, media/schema fields,
   publisher, dependencies, timestamps, and optional publisher signature.
5. Reticulum handles segmentation, sequencing, retransmission, compression,
   checksumming, and reassembly.
6. The receiving adapter requires an explicitly trusted Reticulum identity,
   binds that identity to an allowed LWeb publisher ID, checks the metadata,
   verifies the body length and SHA-256 CID, and calls the existing
   \`publish_local()\` method.
7. The normal LWeb namespace verifier still decides whether the manifest is
   trusted. Reticulum link encryption does not replace LWeb publisher
   signatures or namespace policy.

The metadata is binary MessagePack, not JSON and not an RP13 frame. The
adapter deliberately uses Reticulum's Resource metadata facility rather than
inventing another chunk header or changing CDF/RP13.

## Peer identity and trust

\`trusted_peers\` is a mapping:

\`\`\`python
{
    bytes.fromhex("<16-byte-reticulum-identity-hash>"): "lweb-publisher-id"
}
\`\`\`

The key is the Reticulum **identity hash**, not the Reticulum destination hash
and not an RP13 node ID. The value is the exact publisher ID that identity may
publish as in this namespace. An empty mapping rejects all inbound resources.

The initiator identifies itself over the encrypted link. The adapter uses the
known destination identity on the initiating side and the identified initiator
identity on the responding side. Unknown identities are rejected. Discovery
or an announce alone never grants resource-publication authority.

The namespace must already be configured in \`LWebResourceEngine\`. Production
namespaces should use their existing signature verifier. \`allow_unsigned=True\`
is only appropriate for isolated development/test namespaces. No automatic
namespace installation or trust-on-first-use behavior is added.

## Basic integration

Install Reticulum separately; it is not a required dependency for the RP13 or
LWeb core:

\`\`\`sh
python -m pip install rns
\`\`\`

Initialize one RNS instance for the process, load a persistent identity, and
pass both to the adapter:

\`\`\`python
import RNS
from lweb_resource_engine import LWebResourceEngine
from lweb_reticulum_adapter import LWebReticulumAdapter

rns = RNS.Reticulum(configdir="~/.reticulum")
identity = RNS.Identity.from_file("lweb-identity")

resources = LWebResourceEngine()
# Register the namespace with the faction's real verifier before this point.

adapter = LWebReticulumAdapter(
    resources,
    namespace_authority="venice",
    publisher_id="venice-host-1",
    identity=identity,
    trusted_peers={},  # Populate from the faction's approved peer registry.
)
adapter.start()
print("LWeb Reticulum destination:", adapter.destination.hash.hex())
\`\`\`

To connect, use the other host's announced destination hash with
\`adapter.connect(destination_hash_bytes)\`. Reticulum must already know the
announced destination identity; if it does not, request the path through the
RNS transport and retry after discovery. Once the link is established, call
\`adapter.send_resource(link, "lweb://venice/path/to/resource")\`.

The caller remains responsible for the RNS configuration and interface
lifecycle. The adapter does not start a second \`RNS.Reticulum\` instance.

## Current limits

- The existing Resource Engine defaults to a 1 MiB maximum resource size and
  in-memory object/manifest dictionaries. The adapter never raises that limit.
- This adapter does not yet add durable resource storage, a store-and-forward
  queue, faction federation records, or a topology event projection. Those
  remain host-runtime integration work.
- The sender currently exports resources published by its own configured
  \`publisher_id\`; transparent third-party cache forwarding is deliberately
  deferred until provenance and delegation policy are specified.
- Reticulum transfer completion proves the transport resource completed. It is
  not yet a separate application-level receipt proving that the receiving LWeb
  namespace accepted and committed the manifest.
- The adapter has mock-API unit tests. No live Reticulum daemon, RNode, SDR, or
  physical radio transfer is claimed by those tests.

## Reticulum license note

Reticulum's source repository carries a modified MIT-style license with
additional restrictions, including restrictions on use in systems intended to
cause harm and on use in creating AI/ML training datasets. This project does
not copy or vendor Reticulum source; it treats \`rns\` as an optional external
runtime dependency. Review the current upstream license and intended use before
distributing or deploying it. Running an AI agent over a network is not itself
model training, but using the network to build a prohibited training dataset
would raise a separate license issue.

## Upstream references

- https://reticulum.network/manual/understanding.html
- https://reticulum.network/manual/reference.html
- https://reticulum.network/manual/interfaces.html
- https://reticulum.network/manual/hardware.html
- https://github.com/markqvist/Reticulum
- https://github.com/markqvist/RNode_Firmware
