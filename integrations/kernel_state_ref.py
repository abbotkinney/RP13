"""Safe adapter from RP13 mode-0x2 state references to local Kernel metadata.

RP13's state_id is a receiver-side dictionary index. It is not an operation,
capability, identity credential, or authorization grant.
"""
from dataclasses import dataclass
from typing import Mapping, Sequence
from rp13_codec import decode_reverse_pointer


@dataclass(frozen=True)
class StateBinding:
    machine_id: str
    resource_id: str
    state_digest: str
    schema_version: str
    generation: int

    def validate(self):
        if not all((self.machine_id, self.resource_id, self.schema_version)):
            raise ValueError("state binding fields are required")
        if not self.state_digest.startswith("sha256:") or len(self.state_digest) != 71:
            raise ValueError("state binding requires a full SHA-256 digest")
        if self.generation < 0:
            raise ValueError("generation must be non-negative")


@dataclass(frozen=True)
class KernelStateReference:
    node_id: int
    anchor_index: int
    state_id: int
    latitude_e7: int
    longitude_e7: int
    machine_id: str
    resource_id: str
    state_digest: str
    schema_version: str
    generation: int
    # Deliberately no permission, operation, or executable capability field.


def resolve_kernel_state_reference(
    frame: bytes,
    anchors: Sequence[Mapping[str, int]],
    state_registry: Mapping[int, StateBinding],
) -> KernelStateReference:
    decoded = decode_reverse_pointer(frame, anchors)
    binding = state_registry.get(decoded["state_id"])
    if binding is None:
        raise ValueError("unknown receiver-side state_id")
    binding.validate()
    return KernelStateReference(
        node_id=decoded["node"],
        anchor_index=decoded["rev_ptr"],
        state_id=decoded["state_id"],
        latitude_e7=decoded["lat_e7"],
        longitude_e7=decoded["lon_e7"],
        machine_id=binding.machine_id,
        resource_id=binding.resource_id,
        state_digest=binding.state_digest,
        schema_version=binding.schema_version,
        generation=binding.generation,
    )
