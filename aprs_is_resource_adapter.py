"""Receive published APRS-IS TNC2 position lines as LWeb JSON resources.

This module deliberately does not open a socket or transmit RF. A caller supplies
lines obtained from an APRS-IS feed, file, or other authorized receive source.
Only uncompressed ! and = position reports are currently normalized.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from lweb_resource_engine import LWebResourceEngine, ResourceError, ResourceManifest


_MAX_LINE_BYTES = 512
_STATION = re.compile(r"[A-Z0-9]{1,6}(?:-[0-9]{1,2})?\\Z")
_POSITION = re.compile(
    r"^[!=]"
    r"(?P<lat>\\d{4}\\.\\d{2})(?P<ns>[NS])"
    r"(?P<table>[/\\\\A-Z])"
    r"(?P<lon>\\d{5}\\.\\d{2})(?P<ew>[EW])"
    r"(?P<symbol>[ -~])(?P<comment>.*)$"
)


@dataclass(frozen=True)
class APRSPosition:
    station: str
    destination: str
    path: tuple[str, ...]
    latitude: float
    longitude: float
    symbol_table: str
    symbol: str
    comment: str
    raw_packet: str


@dataclass(frozen=True)
class APRSResourceReceipt:
    manifest: ResourceManifest
    station: str
    received_at: int
    verification: str = "unverified-aprs-is"


def _coordinate(value: str, hemisphere: str, *, latitude: bool) -> float:
    degree_digits = 2 if latitude else 3
    degrees = int(value[:degree_digits])
    minutes = float(value[degree_digits:])
    limit = 90 if latitude else 180
    if minutes >= 60 or degrees > limit or (degrees == limit and minutes != 0):
        raise ValueError("APRS position coordinate is out of range")
    result = degrees + minutes / 60.0
    if hemisphere in ("S", "W"):
        result = -result
    return round(result, 6)


def parse_aprs_is_position(line: str | bytes) -> APRSPosition | None:
    """Parse one TNC2 line; return None for comments and unsupported packet types.

    Mic-E, compressed positions, objects, messages, weather-only reports, and
    third-party encapsulation are intentionally not guessed or partially parsed.
    """
    if isinstance(line, bytes):
        if len(line) > _MAX_LINE_BYTES:
            raise ValueError("APRS-IS line exceeds configured limit")
        try:
            text = line.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("APRS-IS TNC2 lines must be ASCII") from exc
    elif isinstance(line, str):
        try:
            encoded = line.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("APRS-IS TNC2 lines must be ASCII") from exc
        if len(encoded) > _MAX_LINE_BYTES:
            raise ValueError("APRS-IS line exceeds configured limit")
        text = line
    else:
        raise TypeError("line must be str or bytes")

    text = text.rstrip("\\r\\n")
    if not text:
        return None
    if any(ch in text for ch in "\\r\\n\\x00"):
        raise ValueError("APRS-IS input must contain exactly one line")
    if text.startswith("#"):
        return None

    header, separator, information = text.partition(":")
    if not separator or ">" not in header or not information:
        raise ValueError("malformed APRS-IS TNC2 packet")
    station, route = header.split(">", 1)
    station = station.upper()
    if not _STATION.fullmatch(station):
        raise ValueError("invalid APRS source callsign")
    route_parts = route.split(",")
    destination = route_parts[0].upper()
    if not destination or len(destination) > 9:
        raise ValueError("invalid APRS destination")
    path = tuple(part.upper() for part in route_parts[1:])
    if any(not part or len(part) > 16 for part in path):
        raise ValueError("invalid APRS path component")

    # Never unwrap third-party packets: their inner source is not verified here.
    if information.startswith("}"):
        return None
    match = _POSITION.fullmatch(information)
    if match is None:
        return None

    latitude = _coordinate(match.group("lat"), match.group("ns"), latitude=True)
    longitude = _coordinate(match.group("lon"), match.group("ew"), latitude=False)
    return APRSPosition(
        station=station,
        destination=destination,
        path=path,
        latitude=latitude,
        longitude=longitude,
        symbol_table=match.group("table"),
        symbol=match.group("symbol"),
        comment=match.group("comment"),
        raw_packet=text,
    )


class APRSISResourceAdapter:
    """Bind parsed APRS-IS positions to versioned LWeb JSON resources."""

    def __init__(
        self,
        resources: LWebResourceEngine,
        *,
        namespace_authority: str,
        publisher_id: str = "aprs-is-ingress",
        ttl_seconds: int = 86_400,
    ) -> None:
        if not isinstance(resources, LWebResourceEngine):
            raise TypeError("resources must be an LWebResourceEngine")
        if not isinstance(publisher_id, str) or not publisher_id or len(publisher_id) > 128:
            raise ValueError("publisher_id is required and must be at most 128 characters")
        if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or ttl_seconds < 1:
            raise ValueError("ttl_seconds must be a positive integer")
        authority = namespace_authority.lower() if isinstance(namespace_authority, str) else ""
        canonical = resources.canonicalize(f"lweb://{authority}/probe")
        self.authority = canonical[7:].split("/", 1)[0]
        if self.authority not in resources.namespaces:
            raise ResourceError("namespace must be installed before APRS adapter creation")
        self.resources = resources
        self.publisher_id = publisher_id
        self.ttl_seconds = ttl_seconds

    def ingest_line(self, line: str | bytes, *, now_s: int) -> APRSResourceReceipt | None:
        if not isinstance(now_s, int) or isinstance(now_s, bool) or now_s < 0:
            raise ValueError("now_s must be a non-negative integer")
        position = parse_aprs_is_position(line)
        if position is None:
            return None

        name = f"lweb://{self.authority}/aprs/stations/{position.station}"
        rid = self.resources.rid_for(name)
        prior = self.resources.manifests.get(rid, ())
        revision = max((item.revision for item in prior), default=0) + 1
        document: dict[str, Any] = {
            "schema": "lweb.aprs.position.v1",
            "station": position.station,
            "destination": position.destination,
            "path": list(position.path),
            "latitude": position.latitude,
            "longitude": position.longitude,
            "symbol_table": position.symbol_table,
            "symbol": position.symbol,
            "comment": position.comment,
            "raw_packet": position.raw_packet,
            "feed": "APRS-IS",
            "received_at": now_s,
            "source_verification": "unverified-aprs-is",
        }
        body = json.dumps(
            document, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode("ascii")
        manifest = self.resources.publish_local(
            name=name,
            body=body,
            revision=revision,
            media_type="application/json",
            issued_at=now_s,
            expires_at=now_s + self.ttl_seconds,
            publisher=self.publisher_id,
        )
        return APRSResourceReceipt(
            manifest=manifest,
            station=position.station,
            received_at=now_s,
        )
