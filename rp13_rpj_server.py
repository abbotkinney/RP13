"""L-Web server process: authenticated RPJ ingress, unified RP13, resources and LSI.

Production mode requires per-node RPJ HMAC keys and an Ed25519 resource signing
seed. Unsigned L0 is restricted to trusted lab/LAN traffic and cannot invoke
Anycast services.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import tempfile
import time
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

import rp13_rpj
from rp13_rpj_sessions import RPJSessionIssuer, SessionError
from rp13_engine import UnifiedRP13Engine
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from lweb_resource_library import LWebResourceLibrary
from lsi1 import LSIServiceManager, build_phase1_descriptor, SERVICE_ID, METHOD_ID
from nozzle_v2 importclass Gateway:
    GAMES_RESOURCE_NAME = "lweb://games/profile-v1.json"
    GAMES_RESOURCE_KEY = b"games\\x00"
    ANYCAST_TEMPLATE_ID = 250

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
        self.resource_library = LWebResourceLibrary(resource_root)
        self.resource_engine = LWebResourceEngine(library=self.resource_library)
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
ors: bytes, keys: dict[int, bytes],
                 allow_unsigned_l0: bool = False, session_issuer=None, allowed_origins=()):
        self.engine = StateEngine(anchors)
        self.anchors = anchors
        self.keys = keys
        self.allow_unsigned_l0 = allow_unsigned_l0
        self.session_issuer = session_issuer
        self.allowed_origins = frozenset(allowed_origins)
        self.cache = rp13_rpj.IdempotencyCache()


def make_handler(gateway: Gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RPJ/1"

        def _send(self, status: int, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            origin = self.headers.get("Origin")
            if origin and origin in self.server.gateway.allowed_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value):
            self._send(status, json.dumps(value, separators=(",", ":")).encode(),
                       "application/json; charset=utf-8")

        def do_OPTIONS(self):
            origin = self.headers.get("Origin")
            if not origin or origin not in self.server.gateway.allowed_origins:
                self._json(403, {"error": "origin_not_allowed"})
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/v1/health":
                self._json(200, {
                    "rpj": 1, "status": "ok", "unix_s": int(time.time()),
                    "anchor_crc32": f"{self.server.gateway.engine.anchor_hash:08x}",
                })
                return
            prefix = "/v1/tables/"
            if path.startswith(prefix):
                requested = path[len(prefix):].lower()
                actual = f"{self.server.gateway.engine.anchor_hash:08x}"
                if requested != actual:
                    self._json(404, {"error": "table_not_found"})
                    return
                self._send(200, self.server.gateway.anchors,
                           "application/octet-stream")
                return
            self._json(404, {"error": "not_found"})

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("invalid_content_length")
            if length <= 0 or length > 4096:
                raise ValueError("body_size_limit")
            return json.loads(self.rfile.read(length).decode("utf-8"))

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
                key = self.server.gateway.keys.get(claims.node_id)
                if not key:
                    raise ValueError("node has no RPJ signing key")
                envelope = rp13_rpj.sign_envelope(timestamp=int(time.time()), node_id=claims.node_id,
                    frames=[frame], key=key, expires_at=int(time.time()) + 120,
                    correlation_id=payload.get("correlation_id"))
                self._json(200, envelope)
            except (ValueError, UnicodeError, json.JSONDecodeError, SessionError, rp13_rpj.RPJError) as exc:
                self._json(403, {"error": str(exc) or "signing_rejected"})

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and origin not in self.server.gateway.allowed_origins:
                self._json(403, {"error": "origin_not_allowed"})
                return
            path = urlparse(self.path).path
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
            try:
                payload = json.loads(raw.decode("utf-8"))
                env = rp13_rpj.validate_envelope(
                    payload, keyring=self.server.gateway.keys,
                    require_signature=not self.server.gateway.allow_unsigned_l0,
                )
                cache = self.server.gateway.cache
                now = time.monotonic()
                if cache._items.get(env.envelope_id, 0) > now:
                    self._json(409, {
                        "rpj": 1, "id": env.envelope_id,
                        "results": [{"r": "DUPLICATE"}],
                    })
                    return
                results = rp13_rpj.apply_envelope(env, self.server.gateway.engine)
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
                self._json(status, response)
            except UnicodeDecodeError:
                self._json(400, {"error": "body_must_be_utf8"})
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid_json"})
            except rp13_rpj.RPJError as exc:
                self._json(exc.status, {"error": str(exc)})
            except Exception:
                # Do not expose internals or turn unexpected errors into acceptance.
                self._json(500, {"error": "gateway_internal_error"})

        def log_message(self, fmt, *args):
            # Keep default logs concise; deployments should route these to a logger.
            super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", required=True, help="anchors.bin path")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument(
        "--allow-unsigned-l0", action="store_true",
        help="allow unsigned frames for trusted lab/LAN only; never expose publicly",
    )
    args = parser.parse_args()
    anchors = Path(args.anchors).read_bytes()
    if not anchors or len(anchors) % 8:
        raise SystemExit("anchors file must contain whole 8-byte records")
    keys = load_keys()
    if not args.allow_unsigned_l0 and not keys:
        raise SystemExit("production mode requires RPJ_KEYS_JSON with per-node HMAC keys")
    session_issuer = None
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
    gateway = Gateway(anchors, keys, args.allow_unsigned_l0, session_issuer, allowed_origins)
    server = HTTPServer((args.host, args.port), make_handler(gateway))
    server.gateway = gateway
    print(f"RPJ/1 listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
