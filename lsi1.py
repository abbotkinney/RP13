"""Minimal LSI-1 LSI-TAB-1 parser and one-service dispatcher.

This implements the existing LSI-1 draft's fixed-width descriptor container.
The Phase 1 service surface is intentionally limited to one service and one
method; the parser validates the complete container rather than guessing.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct
import time
from typing import Callable


HEADER = struct.Struct(">4sBBHHHHHHHIIIIIII")
SERVICE = struct.Struct(">HBBHHHHIHIHI")
METHOD = struct.Struct(">HHHHHHIIIIIHH")
SCHEMA = struct.Struct(">HBBHHHIHII")
FIELD = struct.Struct(">HHBBHIIIHH")
HEADER_BYTES = 48
SERVICE_BYTES = 28
METHOD_BYTES = 36
SCHEMA_BYTES = 24
FIELD_BYTES = 24
SERVICE_ID = 0xFF01
METHOD_ID = 1
TYPE_BYTES = 7


class LSIError(ValueError):
    pass


@dataclass(frozen=True)
class LSISchemaField:
    schema_id: int
    field_id: int
    type_id: int
    max_length_bytes: int
    name: str


@dataclass(frozen=True)
class LSISchema:
    schema_id: int
    version: int
    kind: int
    max_encoded_bytes: int
    name: str
    fields: tuple[LSISchemaField, ...]


@dataclass(frozen=True)
class LSIMethod:
    service_index: int
    method_id: int
    input_schema_id: int
    output_schema_id: int
    permission_id: int
    flags: int
    transport_mask: int
    default_deadline_ms: int
    max_request_bytes: int
    max_response_bytes: int
    name: str


@dataclass(frozen=True)
class LSIService:
    service_id: int
    major: int
    minor: int
    default_permission_id: int
    name: str
    methods: tuple[LSIMethod, ...]


@dataclass(frozen=True)
class LSIDescriptor:
    services: tuple[LSIService, ...]
    schemas: tuple[LSISchema, ...]
    digest: str


@dataclass(frozen=True)
class InvocationContext:
    caller_id: int
    provider_id: str
    service_id: int
    method_id: int
    request_id: str
    deadline_ms: int


@dataclass(frozen=True)
class LSIResult:
    status: str
    request_id: str
    payload: bytes = b""
    detail: str = ""


def _read_string(raw: bytes, string_offset: int, offset: int, length: int) -> str:
    if length <= 0 or offset < string_offset or offset + length > len(raw):
        raise LSIError("string reference is outside the LSI string pool")
    try:
        value = raw[offset:offset + length].decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise LSIError("LSI string is not valid UTF-8") from exc
    if not value or "\x00" in value:
        raise LSIError("LSI strings must be non-empty and contain no NUL")
    return value


def parse_lsi1(raw: bytes) -> LSIDescriptor:
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise LSIError("LSI descriptor must be bytes")
    raw = bytes(raw)
    if len(raw) < HEADER_BYTES:
        raise LSIError("LSI descriptor is shorter than its header")
    (magic, major, minor, header_bytes, flags, service_count, method_count,
     schema_count, field_count, reserved0, service_offset, method_offset,
     schema_offset, field_offset, string_offset, total_bytes, reserved1) = HEADER.unpack_from(raw)
    if magic != b"LSI1" or (major, minor) != (1, 0) or header_bytes != HEADER_BYTES:
        raise LSIError("unsupported LSI-TAB-1 header")
    if flags or reserved0 or reserved1 or total_bytes != len(raw):
        raise LSIError("unknown flags, non-zero reserved field, or incorrect total_bytes")
    if not service_count or not method_count or not schema_count or not field_count:
        raise LSIError("Phase 1 LSI descriptor requires service, method, schema and field records")
    expected_method = service_offset + service_count * SERVICE_BYTES
    expected_schema = method_offset + method_count * METHOD_BYTES
    expected_field = schema_offset + schema_count * SCHEMA_BYTES
    expected_string = field_offset + field_count * FIELD_BYTES
    if (service_offset != HEADER_BYTES or method_offset != expected_method
            or schema_offset != expected_schema or field_offset != expected_field
            or string_offset != expected_string or string_offset > total_bytes):
        raise LSIError("LSI tables overlap, are out of order, or have invalid offsets")

    strings = lambda off, size: _read_string(raw, string_offset, off, size)
    raw_services = []
    for index in range(service_count):
        rec = SERVICE.unpack_from(raw, service_offset + index * SERVICE_BYTES)
        (service_id, svc_major, svc_minor, svc_flags, first_method,
         method_count_for_service, default_permission, name_off, name_len,
         desc_off, desc_len, reserved) = rec
        if svc_flags or reserved:
            raise LSIError("unknown service flags or non-zero reserved field")
        if first_method + method_count_for_service > method_count:
            raise LSIError("service method range is outside method table")
        if desc_len:
            strings(desc_off, desc_len)
        elif desc_off:
            raise LSIError("absent service description must have zero offset")
        raw_services.append((service_id, svc_major, svc_minor, default_permission,
                             first_method, method_count_for_service, strings(name_off, name_len)))
    if [item[0] for item in raw_services] != sorted({item[0] for item in raw_services}):
        raise LSIError("service IDs must be unique and sorted")

    raw_methods = []
    for index in range(method_count):
        rec = METHOD.unpack_from(raw, method_offset + index * METHOD_BYTES)
        (service_index, method_id, input_schema, output_schema, permission,
         method_flags, transport_mask, deadline, max_request, max_response,
         name_off, name_len, reserved) = rec
        if service_index >= service_count or method_flags or reserved:
            raise LSIError("invalid method service index, flags, or reserved field")
        if not deadline or not max_request or not max_response:
            raise LSIError("method deadline and byte limits must be positive")
        raw_methods.append(LSIMethod(service_index, method_id, input_schema,
                                     output_schema, permission, method_flags,
                                     transport_mask, deadline, max_request,
                                     max_response, strings(name_off, name_len)))
    method_keys = [(m.service_index, m.method_id) for m in raw_methods]
    if method_keys != sorted(set(method_keys)):
        raise LSIError("methods must be unique and sorted by service index and method ID")

    raw_schemas = []
    for index in range(schema_count):
        rec = SCHEMA.unpack_from(raw, schema_offset + index * SCHEMA_BYTES)
        (schema_id, version, kind, first_field, count, schema_flags,
         name_off, name_len, max_encoded, reserved) = rec
        if not schema_id or not version or kind not in (1, 2) or schema_flags or reserved:
            raise LSIError("invalid schema record")
        if first_field + count > field_count or not max_encoded:
            raise LSIError("schema field range or max_encoded_bytes is invalid")
        raw_schemas.append((schema_id, version, kind, first_field, count,
                            max_encoded, strings(name_off, name_len)))
    schema_ids = [item[0] for item in raw_schemas]
    if schema_ids != sorted(set(schema_ids)):
        raise LSIError("schema IDs must be unique and sorted")

    fields = []
    for index in range(field_count):
        rec = FIELD.unpack_from(raw, field_offset + index * FIELD_BYTES)
        (schema_id, field_id, type_id, field_flags, fixed_width, max_length,
         default_value, name_off, name_len, reserved) = rec
        if field_flags or reserved or type_id != TYPE_BYTES or fixed_width or default_value:
            raise LSIError("Phase 1 accepts only bounded bytes fields with zero flags/default")
        if not max_length:
            raise LSIError("bytes field max_length_bytes must be positive")
        fields.append(LSISchemaField(schema_id, field_id, type_id,
                                     max_length, strings(name_off, name_len)))
    field_keys = [(field.schema_id, field.field_id) for field in fields]
    if field_keys != sorted(set(field_keys)):
        raise LSIError("schema fields must be unique and sorted")
    schema_by_id = {}
    claimed_fields = []
    for schema_id, version, kind, first, count, max_encoded, name in raw_schemas:
        selected = tuple(fields[first:first + count])
        if any(field.schema_id != schema_id for field in selected):
            raise LSIError("schema field index points to another schema")
        if any(field.type_id == TYPE_BYTES and max_encoded < 4 + field.max_length_bytes
               for field in selected):
            raise LSIError("schema max_encoded_bytes is smaller than its bounded field")
        claimed_fields.extend(range(first, first + count))
        schema_by_id[schema_id] = LSISchema(schema_id, version, kind, max_encoded, name, selected)
    if sorted(claimed_fields) != list(range(field_count)):
        raise LSIError("schema field ranges overlap or leave unclaimed fields")

    for method in raw_methods:
        if method.input_schema_id and method.input_schema_id not in schema_by_id:
            raise LSIError("method input schema does not exist")
        if method.output_schema_id and method.output_schema_id not in schema_by_id:
            raise LSIError("method output schema does not exist")
        if method.input_schema_id and method.max_request_bytes < schema_by_id[method.input_schema_id].max_encoded_bytes:
            raise LSIError("method max_request_bytes is smaller than its input schema")
        if method.output_schema_id and method.max_response_bytes < schema_by_id[method.output_schema_id].max_encoded_bytes:
            raise LSIError("method max_response_bytes is smaller than its output schema")

    services = []
    for index, (service_id, svc_major, svc_minor, permission, first, count, name) in enumerate(raw_services):
        selected = tuple(raw_methods[first:first + count])
        if any(method.service_index != index for method in selected):
            raise LSIError("service method index points to another service")
        for method in selected:
            if method.input_schema_id and method.input_schema_id not in schema_by_id:
                raise LSIError("method input schema does not exist")
            if method.output_schema_id and method.output_schema_id not in schema_by_id:
                raise LSIError("method output schema does not exist")
        services.append(LSIService(service_id, svc_major, svc_minor, permission, name, selected))
    return LSIDescriptor(tuple(services), tuple(schema_by_id[key] for key in sorted(schema_by_id)),
                         hashlib.sha256(raw).hexdigest())


def encode_bytes_field(value: bytes) -> bytes:
    raw = bytes(value)
    if len(raw) > 0xFFFFFFFF:
        raise LSIError("bytes field exceeds u32 length")
    return len(raw).to_bytes(4, "big") + raw


def decode_bytes_field(payload: bytes, max_length: int) -> bytes:
    raw = bytes(payload)
    if len(raw) < 4:
        raise LSIError("bytes field is missing its u32 length")
    length = int.from_bytes(raw[:4], "big")
    if length > max_length or len(raw) != 4 + length:
        raise LSIError("bytes field length is invalid or exceeds schema bound")
    return raw[4:]


def build_phase1_descriptor() -> bytes:
    """Build the deterministic single-service descriptor used by this server."""
    strings = bytearray()
    refs = {}
    string_offset = HEADER_BYTES + SERVICE_BYTES + METHOD_BYTES + 2 * SCHEMA_BYTES + 2 * FIELD_BYTES
    for value in ("resource_gateway", "fetch_resource", "resource_key",
                  "signed_resource", "resource_key", "resource_body"):
        encoded = value.encode("utf-8")
        refs[value + str(len(refs))] = (string_offset + len(strings), len(encoded))
        strings.extend(encoded)
    # Distinct reference keys keep repeated field/schema labels deterministic.
    names = list(refs.values())
    service_name = names[0]
    method_name = names[1]
    input_schema_name = names[2]
    output_schema_name = names[3]
    input_field_name = names[4]
    output_field_name = names[5]
    service_offset = HEADER_BYTES
    method_offset = service_offset + SERVICE_BYTES
    schema_offset = method_offset + METHOD_BYTES
    field_offset = schema_offset + 2 * SCHEMA_BYTES
    service = SERVICE.pack(SERVICE_ID, 1, 0, 0, 0, 1, 0,
                           service_name[0], service_name[1], 0, 0, 0)
    method = METHOD.pack(0, METHOD_ID, 1, 2, 0, 0, 0, 1000, 10, 8196,
                         method_name[0], method_name[1], 0)
    input_schema = SCHEMA.pack(1, 1, 1, 0, 1, 0, input_schema_name[0],
                               input_schema_name[1], 10, 0)
    output_schema = SCHEMA.pack(2, 1, 1, 1, 1, 0, output_schema_name[0],
                                output_schema_name[1], 8196, 0)
    input_field = FIELD.pack(1, 1, TYPE_BYTES, 0, 0, 6, 0,
                             input_field_name[0], input_field_name[1], 0)
    output_field = FIELD.pack(2, 1, TYPE_BYTES, 0, 0, 8192, 0,
                              output_field_name[0], output_field_name[1], 0)
    total_bytes = string_offset + len(strings)
    header = HEADER.pack(b"LSI1", 1, 0, HEADER_BYTES, 0, 1, 1, 2, 2, 0,
                         service_offset, method_offset, schema_offset,
                         field_offset, string_offset, total_bytes, 0)
    return header + service + method + input_schema + output_schema + input_field + output_field + bytes(strings)


class LSIServiceManager:
    def __init__(self, descriptor_bytes: bytes, *,
                 allowed_callers: dict[int, set[int]] | None = None):
        self.descriptor = parse_lsi1(descriptor_bytes)
        self.allowed_callers = {int(k): set(v) for k, v in (allowed_callers or {}).items()}
        self.handlers: dict[tuple[int, int], Callable] = {}
        self._services = {service.service_id: service for service in self.descriptor.services}

    def register_handler(self, service_id: int, method_id: int, handler: Callable) -> None:
        if not callable(handler):
            raise TypeError("LSI handler must be callable")
        service = self._services.get(service_id)
        if service is None or not any(method.method_id == method_id for method in service.methods):
            raise LSIError("handler does not match a declared LSI service method")
        key = (service_id, method_id)
        if key in self.handlers:
            raise LSIError("LSI handler is already registered")
        self.handlers[key] = handler

    def dispatch(self, *, caller_id: int, service_id: int, method_id: int,
                 payload: bytes, request_id: str, deadline_ms: int | None = None) -> LSIResult:
        service = self._services.get(service_id)
        if service is None:
            return LSIResult("NOT_FOUND", request_id, detail="service is not in descriptor")
        method = next((item for item in service.methods if item.method_id == method_id), None)
        if method is None:
            return LSIResult("NOT_FOUND", request_id, detail="method is not in descriptor")
        if caller_id not in self.allowed_callers.get(service_id, set()):
            return LSIResult("PERMISSION_DENIED", request_id, detail="caller is not allowed for this service")
        limit = method.default_deadline_ms if deadline_ms is None else min(deadline_ms, method.default_deadline_ms)
        if limit <= 0:
            return LSIResult("DEADLINE_EXCEEDED", request_id, detail="invocation deadline expired")
        if len(payload) > method.max_request_bytes:
            return LSIResult("RESOURCE_EXHAUSTED", request_id, detail="request exceeds method byte limit")
        input_schema = next((s for s in self.descriptor.schemas if s.schema_id == method.input_schema_id), None)
        output_schema = next((s for s in self.descriptor.schemas if s.schema_id == method.output_schema_id), None)
        if input_schema is None or output_schema is None or len(input_schema.fields) != 1 or len(output_schema.fields) != 1:
            return LSIResult("UNSUPPORTED_SCHEMA", request_id, detail="Phase 1 requires one bounded bytes field per schema")
        try:
            argument = decode_bytes_field(payload, input_schema.fields[0].max_length_bytes)
        except LSIError as exc:
            return LSIResult("INVALID_ARGUMENT", request_id, detail=str(exc))
        handler = self.handlers.get((service_id, method_id))
        if handler is None:
            return LSIResult("UNAVAILABLE", request_id, detail="service handler is not installed")
        context = InvocationContext(caller_id, "local", service_id, method_id, request_id, limit)
        started = time.monotonic()
        try:
            result = bytes(handler(argument, context))
        except (ValueError, LSIError) as exc:
            return LSIResult("INVALID_ARGUMENT", request_id, detail=str(exc))
        except Exception:
            return LSIResult("INTERNAL", request_id, detail="service handler failed")
        if (time.monotonic() - started) * 1000 > limit:
            return LSIResult("DEADLINE_EXCEEDED", request_id, detail="service exceeded invocation deadline")
        if len(result) > output_schema.fields[0].max_length_bytes or len(result) + 4 > method.max_response_bytes:
            return LSIResult("RESOURCE_EXHAUSTED", request_id, detail="response exceeds method byte limit")
        return LSIResult("OK", request_id, encode_bytes_field(result))

    def dispatch_anycast(self, *, sender_id: int, service_id: int, sub_arg: bytes,
                         page_id: int, action_id: int, frame: bytes) -> LSIResult:
        request_id = hashlib.sha256(bytes(frame)).hexdigest()[:32]
        return self.dispatch(caller_id=sender_id, service_id=service_id,
                             method_id=METHOD_ID, payload=encode_bytes_field(sub_arg),
                             request_id=request_id)
