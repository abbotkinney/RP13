"""L-Web server process: authenticated RPJ ingress, unified RP13, resources and LSI.

Production mode requires per-node RPJ HMAC keys, an Ed25519 resource signing
seed, and an explicit caller allowlist for the Phase 1 Anycast service.
Unsigned L0 is restricted to trusted lab/LAN traffic and cannot invoke WEB_ACTION.
"""
from __future__ import annotations

import argparse
import base64
import json
import ipaddress
import os
import signal
import tempfile
import time
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import rp13_rpj
from rp13_rpj_sessions import RPJSessionIssuer, SessionError
from rp13_engine import UnifiedRP13Engine
from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from lweb_resource_library import LWebResourceLibrary
from lsi1 import LSIServiceManager, build_phase1_descriptor, SERVICE_ID, METHOD_ID
from nozzle_v2 import NozzleV2
from rlink.gateway.collector_adapter import RLinkCollectorAdapter
from phonecian_resource_signing import PhonecianResourceSigner, MAX_LEASE_TICKS


def _monotonic_ms() -> int:
    return int(time.monotonic() * 1000)


class NozzleBlocked(RuntimeError):
    pass


def load_keys() -> dict[int, bytes]:
    raw = os.environ.get("RPJ_KEYS_JSON", "{}")
    try:
        values = json.loads(raw)
        keys = {int(node): bytes.fromhex(value) for node, value in values.items()}
        if any(len(key) < 32 for key in keys.values()):
            raise ValueError("every RPJ HMAC key must be at least 32 bytes")
        return keys
    except (ValueError, TypeError, AttributeError) as exc:
        raise SystemExit(f"invalid RPJ_KEYS_JSON: {exc}") from exc


def load_service_callers() -> dict[int, set[int]]:
    raw = os.environ.get("LWEB_SERVICE_CALLERS_JSON", "{}")
    try:
        values = json.loads(raw)
        result = {int(str(service), 0): {int(str(node), 0) for node in nodes}
                  for service, nodes in values.items()}
        for service, nodes in result.items():
            if not 0xFF00 <= service <= 0xFFFE or any(not 1 <= node <= 0xFEFF for node in nodes):
                raise ValueError("service callers must use Anycast service IDs and unicast node IDs")
        return result
    except (ValueError, TypeError, AttributeError) as exc:
        raise SystemExit(f"invalid LWEB_SERVICE_CALLERS_JSON: {exc}") from exc


class Gateway:
    GAMES_RESOURCE_NAME = "lweb://games/profile-v1.json"
    GAMES_RESOURCE_KEY = b"games\x00"
    ANYCAST_TEMPLATE_ID = 250
    GRAPHQL_MAX_PAGE_SIZE = 500
    GRAPHQL_MAX_OFFSET = 1_000_000

    def __init__(self, anchors: bytes, keys: dict[int, bytes],
                 allow_unsigned_l0: bool = False, session_issuer=None, allowed_origins=(),
                 *, resource_root=None, resource_signing_seed: bytes | None = None,
                 game_profile_path=None, service_callers=None, nozzle=None):
        self.engine = UnifiedRP13Engine(anchors)
        self.state = self.engine.state
        self.anchors = anchors
        self.keys = keys
        self.allow_unsigned_l0 = allow_unsigned_l0
        self.session_issuer = session_issuer
        self.allowed_origins = frozenset(allowed_origins)
        self.cache = rp13_rpj.IdempotencyCache()
        self.nozzle = nozzle or NozzleV2()
        self._temporary_resource_root = None
        if resource_root is None:
            self._temporary_resource_root = tempfile.TemporaryDirectory(prefix="lweb-resource-library-")
            resource_root = self._temporary_resource_root.name
        self.resource_root = Path(resource_root)
        self.resource_library = LWebResourceLibrary(resource_root)
        self.resource_engine = LWebResourceEngine(library=self.resource_library)
        self.map_runtime = LWebMapRuntime(self.engine, self.resource_engine)
        self.rlink_collector = RLinkCollectorAdapter(self)
        self.resource_signer = None
        self.service_manager = LSIServiceManager(
            build_phase1_descriptor(),
            allowed_callers=service_callers or {},
        )
        if resource_signing_seed is not None:
            self.resource_signer = PhonecianResourceSigner(resource_signing_seed)
            self.resource_engine.register_namespace(
                "games", allow_unsigned=False,
                verifier=PhonecianResourceSigner.verify_manifest,
            )
            self._publish_game_profile(game_profile_path)
            self.service_manager.register_handler(
                SERVICE_ID, METHOD_ID, self._fetch_game_profile,
            )
            self.engine.register_template(
                self.ANYCAST_TEMPLATE_ID, actions={1},
                action_profiles={1: "anycast-action-v1"},
            )
            self.engine.register_anycast_service(
                SERVICE_ID, self.service_manager.dispatch_anycast,
            )

    def topology_snapshot(self, *, offset: int = 0, limit: int = 100):
        snapshot = self.map_runtime.snapshot()
        result = {"schema_version": snapshot["schema_version"],
                  "revision": snapshot["revision"], "mnp": snapshot["mnp"]}
        for name in ("nodes", "links", "observations"):
            records = snapshot[name]
            result[name] = records[offset:offset + limit]
            result[f"{name}_total"] = len(records)
        result.update({"offset": offset, "limit": limit,
                       "next_offset": offset + limit
                       if any(offset + limit < len(snapshot[name])
                              for name in ("nodes", "links", "observations")) else None})
        return result

    def resource_catalog(self, *, offset: int = 0, limit: int = 100):
        now_s = int(time.time())
        latest = []
        for versions in self.resource_engine.manifests.values():
            if not versions:
                continue
            manifest = max(versions, key=lambda item: item.revision)
            latest.append({
                "canonical_name": manifest.canonical_name, "rid": manifest.rid,
                "cid": manifest.cid, "revision": manifest.revision, "size": manifest.size,
                "media_type": manifest.media_type, "schema_id": manifest.schema_id,
                "schema_version": manifest.schema_version, "issued_at": manifest.issued_at,
                "expires_at": manifest.expires_at,
                "expired": manifest.expires_at is not None and now_s >= manifest.expires_at,
                "publisher": manifest.publisher, "dependencies": list(manifest.dependencies),
                "signature_present": manifest.signature is not None,
            })
        latest.sort(key=lambda item: item["canonical_name"])
        total = len(latest)
        return {"resources": latest[offset:offset + limit], "total": total,
                "offset": offset, "limit": limit,
                "next_offset": offset + limit if offset + limit < total else None}

    @classmethod
    def page_params(cls, query):
        try:
            offsets, limits = query.get("offset", ["0"]), query.get("limit", ["100"])
            if len(offsets) != 1 or len(limits) != 1:
                raise ValueError
            offset, limit = int(offsets[0]), int(limits[0])
        except (TypeError, ValueError):
            raise ValueError("offset_and_limit_must_be_integers")
        if offset < 0 or offset > cls.GRAPHQL_MAX_OFFSET:
            raise ValueError("offset_out_of_range")
        if limit < 1 or limit > cls.GRAPHQL_MAX_PAGE_SIZE:
            raise ValueError("limit_out_of_range")
        return offset, limit

    def _publish_game_profile(self, game_profile_path=None) -> None:
        path = Path(game_profile_path) if game_profile_path else Path(__file__).with_name("game_profile_v1.json")
        body = path.read_bytes()
        name = self.GAMES_RESOURCE_NAME
        rid = LWebResourceEngine.rid_for(name)
        cid = LWebResourceEngine.cid_for(body)
        versions = self.resource_engine.manifests.get(rid, [])
        now_s = int(time.time())
        if versions:
            latest = versions[-1]
            if (latest.cid == cid and latest.expires_at is not None
                    and latest.expires_at > now_s + 60
                    and PhonecianResourceSigner.verify_manifest(latest)):
                return
            revision = max(item.revision for item in versions) + 1
        else:
            revision = 1
        issued_at = now_s
        expires_at = issued_at + MAX_LEASE_TICKS
        unsigned = SimpleNamespace(
            rid=rid, cid=cid, size=len(body), revision=revision,
            issued_at=issued_at, expires_at=expires_at,
        )
        signature = self.resource_signer.sign_manifest(unsigned)
        self.resource_engine.publish_local(
            name=name, body=body, revision=revision,
            media_type="application/json", issued_at=issued_at,
            expires_at=expires_at, publisher=self.resource_signer.publisher,
            signature=signature,
        )

    def _fetch_game_profile(self, argument: bytes, context) -> bytes:
        if argument != self.GAMES_RESOURCE_KEY:
            raise ValueError("unknown resource key for service 0xFF01")
        resolved = self.resource_engine.resolve(
            self.GAMES_RESOURCE_NAME, now_s=int(time.time()),
            policy=ResolvePolicy(allowed_authorities=frozenset({"games"})),
        )
        if resolved.status is not ResolveStatus.FOUND_LOCAL_CURRENT:
            raise ValueError("signed games resource is not currently available: " + resolved.status.value)
        manifest = self.resource_engine.manifests[resolved.rid][-1]
        if not PhonecianResourceSigner.verify_manifest(manifest):
            raise ValueError("signed games resource failed publisher verification")
        signature = manifest.signature
        lease_ticks = (MAX_LEASE_TICKS if manifest.expires_at is None
                       else manifest.expires_at - manifest.issued_at)
        response = {
            "canonical_name": resolved.canonical_name,
            "rid": resolved.rid,
            "cid": resolved.cid,
            "revision": resolved.revision,
            "size": len(resolved.body),
            "media_type_hint": resolved.media_type,
            "publisher": resolved.publisher,
            "signature_profile": "PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1",
            "public_key_b64": base64.b64encode(signature[:32]).decode("ascii"),
            "signature_b64": base64.b64encode(signature[32:]).decode("ascii"),
            "manifest_signature_b64": base64.b64encode(signature).decode("ascii"),
            "lease_ticks": lease_ticks,
            "object_id": resolved.rid,
            "visibility": "public",
            "content_digest": resolved.cid,
            "locator_id": resolved.cid,
            "storage_provider": 1,
            "point_class": 0,
            "body_b64": base64.b64encode(resolved.body).decode("ascii"),
            "signed_fields": [
                "rid", "cid", "size", "revision", "lease_ticks",
                "object_id", "visibility", "content_digest", "locator_id",
                "storage_provider", "point_class",
            ],
        }
        return json.dumps(response, separators=(",", ":")).encode("utf-8")

    def close(self):
        self.resource_library.close()
        if self._temporary_resource_root is not None:
            self._temporary_resource_root.cleanup()


def make_handler(gateway: Gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = "LWeb/1 RPJ/1"

        def _send(self, status: int, body: bytes, content_type: str, *,
                  identity: int | None = None, frames: int = 1,
                  extra_headers=(), charge: bool = True):
            raw = bytes(body)
            if charge:
                decision = self.server.gateway.nozzle.admit_egress(
                    identity, frames=frames, byte_count=len(raw), now_ms=_monotonic_ms(),
                )
                if not decision.allowed:
                    status, raw, content_type = 429, b"", "application/json; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            origin = self.headers.get("Origin")
            if origin and origin in self.server.gateway.allowed_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            for name, value in extra_headers:
                self.send_header(name, value)
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def _json(self, status: int, value, *, identity: int | None = None, frames: int = 1):
            raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
            self._send(status, raw, "application/json; charset=utf-8",
                       identity=identity, frames=frames)

        def do_OPTIONS(self):
            origin = self.headers.get("Origin")
            if not origin or origin not in self.server.gateway.allowed_origins:
                self._json(403, {"error": "origin_not_allowed"})
                return
            self._send(204, b"", "application/json", extra_headers=(
                ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
                ("Access-Control-Allow-Headers", "Authorization, Content-Type"),
                ("Access-Control-Max-Age", "600"),
            ))

        def _authorize_read_view(self):
            gateway = self.server.gateway
            if gateway.session_issuer is None:
                bind_host = self.server.server_address[0]
                try:
                    local_only = ipaddress.ip_address(bind_host).is_loopback
                except ValueError:
                    local_only = str(bind_host).lower() == "localhost"
                if local_only:
                    return True
                self._json(503, {"error": "read_api_requires_session_issuer_for_non_loopback_bind"})
                return False
            authorization = self.headers.get("Authorization", "")
            if not authorization.startswith("Bearer "):
                self._json(401, {"error": "read_scope_bearer_token_required"})
                return False
            try:
                gateway.session_issuer.verify(authorization[7:], scope="read")
                return True
            except SessionError:
                self._json(403, {"error": "read_scope_denied"})
                return False

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/health" or path == "/" or path.startswith("/api/v1/"):
                self.server.gateway.rlink_collector.dispatch(self, "GET")
                return
            if path == "/v1/health":
                self._json(200, {
                    "rpj": 1, "status": "ok", "unix_s": int(time.time()),
                    "anchor_crc32": f"{self.server.gateway.engine.anchor_hash:08x}",
                    "nozzle": self.server.gateway.nozzle.snapshot(),
                    "resource_library": "ready",
                    "anycast_services": [f"{SERVICE_ID:04x}"] if self.server.gateway.resource_signer else [],
                })
                return
            if path in ("/v1/topology", "/v1/resources"):
                if not self._authorize_read_view():
                    return
                try:
                    offset, limit = self.server.gateway.page_params(parse_qs(parsed.query, keep_blank_values=True))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                if path == "/v1/topology":
                    self._json(200, self.server.gateway.topology_snapshot(offset=offset, limit=limit))
                else:
                    self._json(200, self.server.gateway.resource_catalog(offset=offset, limit=limit))
                return
            prefix = "/v1/tables/"
            if path.startswith(prefix):
                requested = path[len(prefix):].lower()
                actual = f"{self.server.gateway.engine.anchor_hash:08x}"
                if requested != actual:
                    self._json(404, {"error": "table_not_found"})
                    return
                self._send(200, self.server.gateway.anchors, "application/octet-stream")
                return
            self._json(404, {"error": "not_found"})

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("invalid_content_length")
            if length <= 0 or length > 4096:
                raise ValueError("body_size_limit")
            raw = self.rfile.read(length)
            decision = self.server.gateway.nozzle.admit_ingress(
                None, frames=1, byte_count=len(raw), now_ms=_monotonic_ms(),
            )
            if not decision.allowed:
                raise NozzleBlocked(decision.reason)
            return json.loads(raw.decode("utf-8"))

        def _issue_session(self):
            issuer = self.server.gateway.session_issuer
            if issuer is None:
                self._json(503, {"error": "session_issuer_not_configured"})
                return
            try:
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("request must be a JSON object")
                token, claims = issuer.issue(payload.get("join_code"), gateway_id=payload.get("gateway_id"))
                self._json(201, {"token": token, "token_type": "Bearer", "expires_at": claims.expires_at,
                    "node_id": claims.node_id, "gateway_id": claims.gateway_id, "scopes": list(claims.scopes)})
            except NozzleBlocked:
                self._send(429, b"", "application/json", charge=False)
            except (ValueError, UnicodeError, json.JSONDecodeError, SessionError) as exc:
                self._json(401, {"error": str(exc) or "session_issue_failed"})

        def _sign_frame(self):
            issuer = self.server.gateway.session_issuer
            if issuer is None:
                self._json(503, {"error": "session_issuer_not_configured"})
                return
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                self._json(401, {"error": "bearer_token_required"})
                return
            try:
                claims = issuer.verify(auth[7:], scope="publish")
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("request must be a JSON object")
                encoded = payload.get("frame")
                if not isinstance(encoded, str):
                    raise ValueError("frame must be Base64")
                frame = base64.b64decode(encoded, validate=True)
                if len(frame) != 13:
                    raise ValueError("only canonical 13-byte RP-13 frames are accepted")
                per_peer = self.server.gateway.nozzle.admit_ingress(
                    claims.node_id, frames=1, byte_count=len(frame), now_ms=_monotonic_ms(),
                )
                if not per_peer.allowed:
                    self._send(429, b"", "application/json", charge=False)
                    return
                key = self.server.gateway.keys.get(claims.node_id)
                if not key:
                    raise ValueError("node has no RPJ signing key")
                envelope = rp13_rpj.sign_envelope(timestamp=int(time.time()), node_id=claims.node_id,
                    frames=[frame], key=key, expires_at=int(time.time()) + 120,
                    correlation_id=payload.get("correlation_id"))
                self._json(200, envelope, identity=claims.node_id)
            except NozzleBlocked:
                self._send(429, b"", "application/json", charge=False)
            except (ValueError, UnicodeError, json.JSONDecodeError, SessionError, rp13_rpj.RPJError) as exc:
                self._json(403, {"error": str(exc) or "signing_rejected"})

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and origin not in self.server.gateway.allowed_origins:
                self._json(403, {"error": "origin_not_allowed"})
                return
            path = urlparse(self.path).path
            if path.startswith("/api/v1/"):
                self.server.gateway.rlink_collector.dispatch(self, "POST")
                return
            if path == "/v1/session":
                self._issue_session()
                return
            if path == "/v1/sign":
                self._sign_frame()
                return
            if path != "/v1/frames":
                self._json(404, {"error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "invalid_content_length"})
                return
            if length <= 0 or length > rp13_rpj.MAX_BODY_BYTES:
                self._json(413, {"error": "body_size_limit"})
                return
            raw = self.rfile.read(length)
            shared = self.server.gateway.nozzle.admit_ingress(
                None, frames=1, byte_count=len(raw), now_ms=_monotonic_ms(),
            )
            if not shared.allowed:
                self._send(429, b"", "application/json", charge=False)
                return
            authenticated_identity = None
            try:
                payload = json.loads(raw.decode("utf-8"))
                env = rp13_rpj.validate_envelope(
                    payload, keyring=self.server.gateway.keys,
                    require_signature=not self.server.gateway.allow_unsigned_l0,
                )
                authenticated_identity = env.node_id if env.signed else None
                if not env.signed and any(frame[0] & 0x3F == 0x22 for frame in env.frames):
                    raise rp13_rpj.RPJError("unsigned L0 cannot invoke WEB_ACTION", 401)
                per_peer = self.server.gateway.nozzle.admit_ingress(
                    authenticated_identity, frames=len(env.frames),
                    byte_count=sum(len(frame) for frame in env.frames),
                    now_ms=_monotonic_ms(),
                )
                if not per_peer.allowed:
                    self._send(429, b"", "application/json", charge=False)
                    return
                cache = self.server.gateway.cache
                now = time.monotonic()
                if cache._items.get(env.envelope_id, 0) > now:
                    self._json(409, {
                        "rpj": 1, "id": env.envelope_id,
                        "results": [{"r": "DUPLICATE"}],
                    }, identity=authenticated_identity)
                    return
                results = rp13_rpj.apply_envelope(env, self.server.gateway.engine)
                if any(item.get("r") == "APPLIED" for item in results):
                    self.server.gateway.map_runtime.refresh_from_engine()
                cache.seen_or_add(env.envelope_id, now=now)
                failed = [item for item in results if item["r"] != "APPLIED"]
                if failed and len(failed) < len(results):
                    status = 207
                elif not failed:
                    status = 202
                elif any(item["r"] == "DROP_EXPIRED_LEASE" for item in failed):
                    status = 410
                elif any(item["r"] in ("DROP_BAD_ID", "DROP_OUT_OF_BOUNDS") for item in failed):
                    status = 422
                elif any(item["r"] == "DROP_AMBIGUOUS_HOST" for item in failed):
                    status = 409
                else:
                    status = 412
                response = {"rpj": 1, "id": env.envelope_id, "results": results}
                if env.correlation_id is not None:
                    response["c"] = env.correlation_id
                self._json(status, response, identity=authenticated_identity,
                           frames=max(1, len(results)))
            except UnicodeDecodeError:
                self._json(400, {"error": "body_must_be_utf8"})
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid_json"})
            except rp13_rpj.RPJError as exc:
                self._json(exc.status, {"error": str(exc)}, identity=authenticated_identity)
            except Exception:
                self._json(500, {"error": "gateway_internal_error"}, identity=authenticated_identity)

        def send_error(self, code, message=None, explain=None):
            self._json(code, {"error": "http_error", "status": int(code)})

        def log_message(self, fmt, *args):
            super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", required=True, help="anchors.bin path")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--resource-root", default="./lweb-resource-store")
    parser.add_argument("--game-profile", default=str(Path(__file__).with_name("game_profile_v1.json")))
    parser.add_argument("--nozzle-off", action="store_true",
                        help="master data-plane off switch; no ingress or egress is admitted")
    parser.add_argument(
        "--allow-unsigned-l0", action="store_true",
        help="allow unsigned L0 frames for trusted lab/LAN only; WEB_ACTION remains blocked",
    )
    args = parser.parse_args()
    args = parser.parse_args()
    session_issuer = None
    gateway = None
    server = None

    def handle_sigterm(_signum, _frame):
        # Raising exits startup or serve_forever while still running cleanup.
        raise SystemExit(0)

    previous_sigterm_handler = signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        anchors = Path(args.anchors).read_bytes()
        if not anchors or len(anchors) % 8:
            raise SystemExit("anchors file must contain whole 8-byte records")
        keys = load_keys()
        if not args.allow_unsigned_l0 and not keys:
            raise SystemExit("production mode requires RPJ_KEYS_JSON with per-node HMAC keys")
        seed_hex = os.environ.get("LWEB_RESOURCE_SIGNING_SEED_HEX", "")
        if not seed_hex:
            raise SystemExit("LWEB_RESOURCE_SIGNING_SEED_HEX is required; unsigned resources are disabled")
        try:
            resource_seed = bytes.fromhex(seed_hex)
            if len(resource_seed) != 32:
                raise ValueError("seed must be exactly 32 bytes")
        except ValueError as exc:
            raise SystemExit(f"invalid LWEB_RESOURCE_SIGNING_SEED_HEX: {exc}") from exc
        service_callers = load_service_callers()
        if not service_callers.get(SERVICE_ID):
            raise SystemExit("LWEB_SERVICE_CALLERS_JSON must allow at least one caller for service 0xFF01")
        session_secret_hex = os.environ.get("RPJ_SESSION_SECRET", "")
        join_codes_raw = os.environ.get("RPJ_JOIN_TOKENS_JSON", "{}")
        if session_secret_hex or join_codes_raw != "{}":
            try:
                session_secret = bytes.fromhex(session_secret_hex)
                join_codes = json.loads(join_codes_raw)
                session_issuer = RPJSessionIssuer(session_secret, join_codes, store_path=os.environ.get("RPJ_SESSION_DB", "rpj_sessions.sqlite3"))
            except (ValueError, TypeError, AttributeError) as exc:
                raise SystemExit(f"invalid RPJ session issuer configuration: {exc}") from exc
        allowed_origins = [value.strip() for value in os.environ.get("RPJ_BROWSER_ORIGINS", "").split(",") if value.strip()]
        if session_issuer is not None and not allowed_origins:
            raise SystemExit("RPJ_BROWSER_ORIGINS must list the exact HTTPS Canoe origins when browser sessions are enabled")
        gateway = Gateway(
            anchors, keys, args.allow_unsigned_l0, session_issuer, allowed_origins,
            resource_root=args.resource_root, resource_signing_seed=resource_seed,
            game_profile_path=args.game_profile, service_callers=service_callers,
        )
        if args.nozzle_off:
            gateway.nozzle.set_enabled(False)
        server = HTTPServer((args.host, args.port), make_handler(gateway))
        server.gateway = gateway
        print(f"L-Web Server (RPJ/1) listening on http://{args.host}:{args.port}")
    
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm_handler)
        try:
            if server is not None:
                server.server_close()
        finally:
            try:
                if gateway is not None:
                    gateway.close()
            finally:
                if session_issuer is not None:
                    session_issuer.db.close()


if __name__ == "__main__":
    main()
