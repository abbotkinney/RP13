# LWeb RPJ over LXMF

**Status:** first LXMF message-carrier integration; optional dependency; tests use a mocked LXMRouter. No live radio or propagation-network transfer is claimed.

## Layer placement

LXMF is a message-delivery carrier over Reticulum. It is not a replacement for RP-13, RPJ, the LWeb Resource Engine, the node identity system, or the mesh authorization layer.

- RP-13 remains the canonical 13-byte frame.
- RPJ v1 carries one to sixteen unchanged RP-13 frames and provides the L1 node-key signature and expiry.
- LXMF supplies signed, encrypted message delivery and can use direct, opportunistic, or propagated delivery.
- The receiving adapter checks the LXMF signature, the pinned LXMF source-destination-to-RP-13-node binding, the RPJ HMAC, expiry, and frame validity before the existing StateEngine sees any frame.
- Duplicate RPJ envelopes are suppressed before application.

The existing `lweb_reticulum_adapter.py` is a separate resource-transfer adapter using Reticulum Links and Resources. This LXMF adapter carries RPJ message envelopes. They are complementary carriers over the same caller-owned Reticulum instance.

## Identity namespaces are not interchangeable

`trusted_sources` maps 16-byte **LXMF delivery destination hashes** to remote RP-13 node IDs. `local_node_id` binds the local LXMF source destination to the local RP-13 node. `keyring` must contain both the local node's signing key and every trusted remote node's verification key. These are not Reticulum identity hashes, destination hashes from arbitrary RNS destinations, or Canoe gateway IDs.

An LXMF signature proves the LXMF source message signature was validated. The explicit trusted-source mapping binds that source to an RP-13 node. The RPJ HMAC then verifies that node's envelope. None of these checks should be replaced by a sigil/XOR reachability challenge.

## Setup

Install the optional upstream package in the host environment:

```sh
python -m pip install lxmf
```

The host initializes Reticulum and LXMF once, persists its Reticulum identity, registers its delivery destination, and constructs the adapter with the already configured RP-13 StateEngine:

```python
import RNS
import LXMF
from lweb_lxmf_adapter import LWebLXMFAdapter

rns = RNS.Reticulum()  # Configure the required RNS interfaces separately.
router = LXMF.LXMRouter(storagepath="./lweb-lxmf")
identity = RNS.Identity.from_file("./lweb-identity")
source = router.register_delivery_identity(identity, display_name="LWeb node")

adapter = LWebLXMFAdapter(
    router,
    source,
    state_engine,
    local_node_id=8,
    trusted_sources={
        bytes.fromhex("<16-byte-LXMF-delivery-destination-hash>"): 7,
    },
    keyring={
        7: bytes.fromhex("<64-hex-character-peer-RPJ-key>"),
        8: bytes.fromhex("<64-hex-character-local-RPJ-key>"),
    },
)
router.announce(source.hash)
```

Send an existing canonical frame to a known LXMF delivery destination:

```python
adapter.send_frames(
    destination,
    node_id=7,
    frames=[rp13_frame],
    key=bytes.fromhex("<64-hex-character-RPJ-HMAC-key>"),
    desired_method=LXMF.LXMessage.DIRECT,
)
```

The adapter registers one delivery callback on the supplied router. If the host already owns a delivery callback, compose callbacks at the host/router boundary rather than silently replacing one.

## Wire profile

The LXMF content is a bounded UTF-8 carrier string:

- Prefix: `LWEB-RPJ/1\n`
- Body: compact RPJ v1 JSON
- RPJ frame bytes: unchanged Base64 values in `f`

The JSON is an application payload inside LXMF, not a new RP-13 frame and not a competing LXMF wire format. The current adapter caps the content string at 24 KiB; RPJ itself remains limited to 16 frames and 16 KiB JSON request bodies, so the tighter effective limit is RPJ's validator.

## Delivery semantics and limits

- `handle_outbound()` queues work with the LXMRouter; it does not mean the recipient has accepted the RP-13 frames.
- The callback runs after LXMF delivery. The adapter emits an application receipt only after RPJ validation and StateEngine admission.
- The current in-memory duplicate cache resets on process restart.
- Peer trust is statically provisioned. Dynamic sentinel/crawlway authorization, membership leases, and group rendezvous are not inferred from LXMF announces.
- This adapter does not start or configure RNS interfaces. LoRa operation requires an actual supported radio/interface and correct regional configuration.
- Tests use mocked LXMF objects. A live end-to-end test still needs two configured RNS/LXMF hosts and a reachable interface or propagation node.

## Upstream API references

- [LXMF sender example](https://github.com/markqvist/LXMF/blob/master/docs/example_sender.py)
- [LXMF receiver example](https://github.com/markqvist/LXMF/blob/master/docs/example_receiver.py)
- [LXMF project documentation](https://github.com/markqvist/LXMF)
- [Reticulum manual](https://reticulum.network/manual/)
