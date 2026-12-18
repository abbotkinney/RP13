#!/usr/bin/env python3
"""L-Web MCP server, version 2 (2026-12-17). Zero dependencies, Python 3.9+.

Tools (all pure functions: no radio, no network, no files, no state):
  json_to_frame, frame_to_json, inspect_frame, compose, simulate_mesh, describe_lweb

Security model
  * Self-contained codec. It no longer imports ghost_hub_v2, so loading the MCP never
    runs hub code or pulls in BLE / Reticulum / websockets / Meshtastic.
  * Strict input validation: every number is range-checked (no silent wraparound),
    unknown arguments are refused, hex and text inputs have hard length caps.
  * The 3-byte ref_id (reverse-pointer tag) stays locked to 0 until its safeguards exist.
  * EXECUTION frames are never produced from plain English; json_to_frame needs
    allow_execution=true for them.
  * Errors are generic codes. No exception text, paths or tracebacks reach the caller.
  * Frames carry a CRC, not authentication. The 6-byte mac field is never verified here,
    and every decode says so.

Transports
  stdio (default)      : for a client on the same machine.
  --http               : Streamable HTTP, POST /mcp only.
     - binds 127.0.0.1 unless --host is given
     - Bearer header only (token from LWEB_TOKEN_FILE, mode 0600, or LWEB_TOKEN); 32+ chars;
       several tokens allowed, one per line in the file, for rotation
     - any query string is refused; logs never include query strings or headers
     - Host and Origin headers checked against an allow-list (DNS-rebinding defence)
     - a non-loopback bind needs TLS (--tls-cert/--tls-key), or a Tailscale 100.64.0.0/10
       address, or the explicit --allow-plaintext flag (for a container published to loopback)
     - --open (no token) only on loopback
     - per-IP rate limit, auth-failure lockout, connection cap, socket timeouts,
       64 KB body cap, batch cap
"""
import sys, os, re, json, zlib, struct, hmac, time, threading, ipaddress, stat

VERSION = "2.0.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

# ============================== CODEC ==============================
HEADER_FORMAT = "!BBBIIH"            # flags, mod_hint, ttl, src_id, dst_id, crc16
HEADER_SIZE = 13
BROADCAST = 0xFFFFFFFF
FLAG_PUBLIC_CHIRP, FLAG_PRIVATE_ENC, FLAG_MORE_FRAGS, FLAG_CONTROL, FLAG_FRAGMENTED = 1, 2, 4, 8, 16
FLAG_NAMES = [(1, "PUBLIC_CHIRP"), (2, "PRIVATE_ENC"), (4, "MORE_FRAGS"), (8, "CONTROL"), (16, "FRAGMENTED")]
RP13_LEN, RP13E_LEN = 12, 19
OP_NAMES = {1: "PRESENCE", 2: "CAPABILITY", 3: "INTENT", 4: "NEGOTIATION", 5: "EXECUTION",
            6: "PROPOSE_EXT", 7: "DRIP_PULL", 8: "DRIP_PUSH"}
OP_EXECUTION = 5
MOD_HINTS = (1, 2)                   # 1 fast (SF7), 2 deep range (SF12)
TTL_MAX = 15
REF_ID_LOCKED = True

MAX_HEX_CHARS = 2 * (HEADER_SIZE + RP13E_LEN) + 64   # room for separators only
MAX_TEXT = 280
SIM_MAX_NODES = 64


class ToolError(Exception):
    """A caller-facing error with a stable code. Its message is safe to show."""
    def __init__(self, code, msg):
        super().__init__(msg); self.code = code; self.msg = msg


def crc16(payload: bytes) -> int:
    return zlib.crc32(payload) & 0xFFFF


def pack_frame(flags, mod_hint, ttl, src, dst, payload: bytes) -> bytes:
    return struct.pack(HEADER_FORMAT, flags, mod_hint, ttl, src, dst, crc16(payload)) + payload


def unpack_frame(raw: bytes):
    if len(raw) not in (HEADER_SIZE + RP13_LEN, HEADER_SIZE + RP13E_LEN):
        raise ToolError("bad_length", f"frame must be {HEADER_SIZE + RP13_LEN} (RP13) or "
                                      f"{HEADER_SIZE + RP13E_LEN} (RP13E) bytes")
    flags, mod, ttl, src, dst, crc = struct.unpack(HEADER_FORMAT, raw[:HEADER_SIZE])
    payload = raw[HEADER_SIZE:]
    if crc16(payload) != crc:
        raise ToolError("bad_crc", "CRC mismatch: corrupted or not an L-Web frame")
    if flags & (FLAG_FRAGMENTED | FLAG_MORE_FRAGS):
        raise ToolError("fragment", "fragmented frames are not decoded by this tool")
    if flags & FLAG_PRIVATE_ENC:
        raise ToolError("encrypted", "encrypted frames are not decoded by this tool")
    return {"flags": flags, "mod_hint": mod, "ttl": ttl, "src_id": src, "dst_id": dst}, payload


# ============================== VALIDATION ==============================
def _int(args, key, lo, hi, default=None):
    v = args.get(key, default)
    if v is None:
        raise ToolError("missing", f"{key} is required")
    if isinstance(v, bool) or not isinstance(v, int):
        raise ToolError("bad_type", f"{key} must be an integer")
    if not lo <= v <= hi:
        raise ToolError("out_of_range", f"{key} must be between {lo} and {hi}")
    return v


def _bool(args, key, default=False):
    v = args.get(key, default)
    if not isinstance(v, bool):
        raise ToolError("bad_type", f"{key} must be true or false")
    return v


def _only(args, allowed):
    if not isinstance(args, dict):
        raise ToolError("bad_type", "arguments must be an object")
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise ToolError("unknown_argument", "unknown argument(s): " + ", ".join(extra[:5]))


def _hex(args, key="wire_hex"):
    v = args.get(key)
    if not isinstance(v, str):
        raise ToolError("bad_type", f"{key} must be a hex string")
    if len(v) > MAX_HEX_CHARS:
        raise ToolError("too_long", f"{key} is too long")
    clean = re.sub(r"[\s:]", "", v)
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", clean):
        raise ToolError("bad_hex", f"{key} must be whole bytes of hex")
    return bytes.fromhex(clean)


# ============================== MESSAGE ==============================
def _build_payload(a, extended):
    op = _int(a, "op", 1, 255, 1)
    node = _int(a, "node_id", 0, 0xFFFFFFFF, 0)
    subj = _int(a, "subject", 0, 0xFFFF, 0)
    param = _int(a, "param", 0, 0xFFFF, 0)
    nonce = _int(a, "nonce", 0, 255, 0)
    ref = _int(a, "ref_id", 0, 0xFFFFFF, 0)
    if REF_ID_LOCKED and ref != 0:
        raise ToolError("ref_id_locked", "ref_id is locked to 0 until its safeguards are finished")
    if op == OP_EXECUTION and not _bool(a, "allow_execution"):
        raise ToolError("execution_needs_consent", "EXECUTION frames need allow_execution=true")
    if not extended:
        return bytes([op]) + node.to_bytes(4, "big") + subj.to_bytes(2, "big") \
            + param.to_bytes(2, "big") + bytes([nonce, 0, 0])
    mac = a.get("mac", [0] * 6)
    if (not isinstance(mac, list) or len(mac) != 6 or
            any(isinstance(b, bool) or not isinstance(b, int) or not 0 <= b <= 255 for b in mac)):
        raise ToolError("bad_mac", "mac must be a list of exactly 6 integers 0-255")
    return bytes([op]) + node.to_bytes(4, "big") + ref.to_bytes(3, "big") + subj.to_bytes(2, "big") \
        + param.to_bytes(2, "big") + bytes([nonce]) + bytes(mac)


def _parse_payload(p):
    out = {"op": p[0], "op_name": OP_NAMES.get(p[0], "UNKNOWN"), "node_id": int.from_bytes(p[1:5], "big")}
    if len(p) == RP13E_LEN:
        out.update(kind="RP13E", ref_id=int.from_bytes(p[5:8], "big"),
                   subject=int.from_bytes(p[8:10], "big"), param=int.from_bytes(p[10:12], "big"),
                   nonce=p[12], mac=list(p[13:19]))
        if REF_ID_LOCKED and out["ref_id"] != 0:
            raise ToolError("ref_id_locked", "frame carries a nonzero ref_id, which is locked to 0")
    else:
        if p[10] or p[11]:
            raise ToolError("bad_padding", "RP13 padding bytes must be zero")
        out.update(kind="RP13", subject=int.from_bytes(p[5:7], "big"),
                   param=int.from_bytes(p[7:9], "big"), nonce=p[9])
    return out


def _flags(f):
    return [n for b, n in FLAG_NAMES if f & b]


def _english(hdr, m):
    who = "everyone (broadcast)" if hdr["dst_id"] == BROADCAST else f"node {hdr['dst_id']}"
    s = f"Node {hdr['src_id']} sends a {m['op_name']} frame to {who}"
    s += {"PRESENCE": ", announcing it is here",
          "CAPABILITY": ", advertising what it can do",
          "INTENT": f", proposing subject {m['subject']}",
          "EXECUTION": f", asking to run action {m['subject']} (param {m['param']})"}.get(m["op_name"], "")
    return s + f". TTL {hdr['ttl']} hop(s)."


AUTH_NOTE = "CRC only. Not authenticated: the mac field is not verified, so anyone could have sent this."


# ============================== TOOLS ==============================
ENC_ARGS = ("op", "node_id", "dst_id", "subject", "param", "nonce", "ref_id", "mac",
            "ttl", "mod_hint", "extended", "allow_execution")


def json_to_frame(a):
    _only(a, ENC_ARGS)
    extended = _bool(a, "extended") or "mac" in a or "ref_id" in a
    payload = _build_payload(a, extended)
    src = _int(a, "node_id", 0, 0xFFFFFFFF, 0)
    dst = _int(a, "dst_id", 0, 0xFFFFFFFF, BROADCAST)
    ttl = _int(a, "ttl", 0, TTL_MAX, 4)
    mod = _int(a, "mod_hint", 1, 2, 1)
    wire = pack_frame(FLAG_PUBLIC_CHIRP, mod, ttl, src, dst, payload)
    return {"wire_hex": wire.hex(), "wire_len": len(wire), "kind": "RP13E" if extended else "RP13",
            "auth": AUTH_NOTE}


def _decode(a):
    _only(a, ("wire_hex",))
    hdr, payload = unpack_frame(_hex(a))
    msg = _parse_payload(payload)
    if msg["node_id"] != hdr["src_id"]:
        raise ToolError("id_mismatch", "payload node_id does not match header src_id")
    if hdr["mod_hint"] & 0x0F not in MOD_HINTS or hdr["ttl"] > TTL_MAX:
        raise ToolError("bad_header", "unknown modulation hint or TTL above limit")
    return hdr, msg


def frame_to_json(a):
    hdr, msg = _decode(a)
    return {"header": hdr, "message": msg, "auth": AUTH_NOTE}


def inspect_frame(a):
    hdr, msg = _decode(a)
    return {"crc_ok": True, "kind": msg["kind"], "flags": _flags(hdr["flags"]), "header": hdr,
            "message": msg, "english": _english(hdr, msg), "auth": AUTH_NOTE}


_OP_WORDS = [  # checked in order; first whole-word hit wins. EXECUTION is never inferred.
    (3, r"\b(want|wants|need|needs|propose|proposes|intent)\b"),
    (2, r"\b(can|capable|capability|capabilities|offer|offers|support|supports)\b"),
    (1, r"\b(here|present|alive|announce|announces|online)\b"),
]


def compose(a):
    _only(a, ("text", "node_id", "subject", "param"))
    text = a.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("bad_type", "text must be a non-empty string")
    if len(text) > MAX_TEXT:
        raise ToolError("too_long", f"text is limited to {MAX_TEXT} characters")
    low = text.lower()
    if re.search(r"\b(run|execute|trigger|turn on|turn off|open|close|unlock|lock|start|stop|fire)\b", low):
        raise ToolError("execution_needs_consent",
                        "this sounds like a command (EXECUTION). Build it with json_to_frame and "
                        "allow_execution=true so the choice is explicit")
    op = next((o for o, pat in _OP_WORDS if re.search(pat, low)), 1)
    src = _int(a, "node_id", 0, 0xFFFFFFFF, 0)
    m = re.search(r"\bfrom\s+node\s*(\d{1,10})\b", low)
    if m: src = int(m.group(1))
    dst = BROADCAST
    m = re.search(r"\b(?:to|tell|ask)\s+node\s*(\d{1,10})\b", low)
    if m and not re.search(r"\b(everyone|everybody|all nodes|broadcast)\b", low):
        dst = int(m.group(1))
    if src > 0xFFFFFFFF or dst > 0xFFFFFFFF:
        raise ToolError("out_of_range", "node numbers must fit in 32 bits")
    built = {"op": op, "node_id": src, "dst_id": dst,
             "subject": _int(a, "subject", 0, 0xFFFF, 0), "param": _int(a, "param", 0, 0xFFFF, 0)}
    f = json_to_frame(built)
    hdr = {"src_id": src, "dst_id": dst, "ttl": 4}
    return {"understood": {"opcode": OP_NAMES[op], "from_node": src,
                           "to": "broadcast" if dst == BROADCAST else dst},
            "english": _english(hdr, {"op_name": OP_NAMES[op], "subject": built["subject"],
                                      "param": built["param"]}),
            "wire_hex": f["wire_hex"], "kind": f["kind"],
            "note": "Heuristic parse; check 'understood' before using the bytes."}


def simulate_mesh(a):
    _only(a, ("nodes", "ttl"))
    n = _int(a, "nodes", 2, SIM_MAX_NODES, 4)
    ttl = _int(a, "ttl", 0, TTL_MAX, 4)
    seen, path, frontier = set(), [], [(0, ttl)]
    while frontier:
        nxt = []
        for node, t in frontier:
            if node in seen:
                continue
            seen.add(node); path.append(node)
            if t > 0:
                nxt += [(nb, t - 1) for nb in (node - 1, node + 1) if 0 <= nb < n and nb not in seen]
        frontier = nxt
    return {"nodes": n, "ttl": ttl, "reached": len(seen), "hop_path": path,
            "transmissions": len(path), "note": "line topology; managed flood, each node relays once"}


def describe_lweb(a):
    _only(a, ())
    return {"text": "L-Web carries one small frame over any radio or IP link: a 13-byte header (flags, "
            "modulation hint, TTL, 4-byte source, 4-byte destination, CRC) and a 12-byte RP13 or 19-byte "
            "RP13E payload. Frames are integrity-checked, not authenticated. These tools only convert and "
            "simulate; nothing is transmitted. The 3-byte ref_id is locked to 0 for now."}


TOOLS = {
    "json_to_frame": (json_to_frame, "Encode a message into L-Web wire bytes (hex). Nothing is sent.", {
        "type": "object", "additionalProperties": False, "properties": {
            "op": {"type": "integer", "minimum": 1, "maximum": 255},
            "node_id": {"type": "integer", "minimum": 0, "maximum": 4294967295},
            "dst_id": {"type": "integer", "minimum": 0, "maximum": 4294967295},
            "subject": {"type": "integer", "minimum": 0, "maximum": 65535},
            "param": {"type": "integer", "minimum": 0, "maximum": 65535},
            "nonce": {"type": "integer", "minimum": 0, "maximum": 255},
            "ref_id": {"type": "integer", "minimum": 0, "maximum": 0, "description": "locked to 0"},
            "mac": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 255},
                    "minItems": 6, "maxItems": 6},
            "ttl": {"type": "integer", "minimum": 0, "maximum": TTL_MAX},
            "mod_hint": {"type": "integer", "enum": [1, 2]},
            "extended": {"type": "boolean", "description": "RP13E (19-byte) payload"},
            "allow_execution": {"type": "boolean", "description": "required for op 5 (EXECUTION)"}}}),
    "frame_to_json": (frame_to_json, "Decode L-Web wire bytes (hex) to JSON. Checks length and CRC.", {
        "type": "object", "additionalProperties": False, "required": ["wire_hex"],
        "properties": {"wire_hex": {"type": "string", "maxLength": MAX_HEX_CHARS}}}),
    "inspect_frame": (inspect_frame, "Decode a frame, check it, and explain it in plain English.", {
        "type": "object", "additionalProperties": False, "required": ["wire_hex"],
        "properties": {"wire_hex": {"type": "string", "maxLength": MAX_HEX_CHARS}}}),
    "compose": (compose, "Turn a short plain-English line into a frame. Never builds commands.", {
        "type": "object", "additionalProperties": False, "required": ["text"], "properties": {
            "text": {"type": "string", "maxLength": MAX_TEXT},
            "node_id": {"type": "integer", "minimum": 0, "maximum": 4294967295},
            "subject": {"type": "integer", "minimum": 0, "maximum": 65535},
            "param": {"type": "integer", "minimum": 0, "maximum": 65535}}}),
    "simulate_mesh": (simulate_mesh, "Simulate a managed flood across up to 64 in-memory nodes.", {
        "type": "object", "additionalProperties": False, "properties": {
            "nodes": {"type": "integer", "minimum": 2, "maximum": SIM_MAX_NODES},
            "ttl": {"type": "integer", "minimum": 0, "maximum": TTL_MAX}}}),
    "describe_lweb": (describe_lweb, "Explain L-Web in one paragraph.", {
        "type": "object", "additionalProperties": False, "properties": {}}),
}
TOOL_ANNOTATIONS = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                    "openWorldHint": False}

# ============================== JSON-RPC ==============================
MAX_BATCH = 16


def handle(req):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    mid, method = req.get("id"), req.get("method")
    if mid is not None and not isinstance(mid, (str, int)) or isinstance(mid, bool):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid id"}}
    if isinstance(mid, str) and len(mid) > 128:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid id"}}
    params = req.get("params", {})
    if not isinstance(params, dict):
        params = {}

    def ok(r): return {"jsonrpc": "2.0", "id": mid, "result": r}
    def err(c, m): return {"jsonrpc": "2.0", "id": mid, "error": {"code": c, "message": m}}

    if not isinstance(method, str):
        return err(-32600, "invalid request")
    if method.startswith("notifications/"):
        return None
    if method == "initialize":
        pv = params.get("protocolVersion")
        return ok({"protocolVersion": pv if pv in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "lweb", "version": VERSION}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": TOOL_ANNOTATIONS}
                             for n, (_, d, s) in TOOLS.items()]})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in TOOLS:
            return err(-32602, "unknown tool")
        try:
            out = TOOLS[name][0](args if args is not None else {})
            return ok({"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out})
        except ToolError as e:
            out = {"error": e.code, "message": e.msg}
        except Exception:
            out = {"error": "internal", "message": "the tool failed"}
        return ok({"content": [{"type": "text", "text": json.dumps(out)}], "isError": True})
    if mid is None:
        return None
    return err(-32601, "unknown method")


def handle_any(msg):
    if isinstance(msg, list):
        if not msg or len(msg) > MAX_BATCH:
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "bad batch size"}}
        out = [r for r in (handle(m) for m in msg) if r is not None]
        return out or None
    return handle(msg)


def _loads(b):
    def no_const(_): raise ValueError("non-finite number")
    return json.loads(b, parse_constant=no_const)


# ============================== STDIO ==============================
MAX_LINE = 64 * 1024


def main_stdio():
    for line in sys.stdin.buffer:
        if len(line) > MAX_LINE:
            r = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "message too large"}}
        else:
            line = line.strip()
            if not line:
                continue
            try:
                r = handle_any(_loads(line))
            except Exception:
                r = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if r is not None:
            sys.stdout.write(json.dumps(r) + "\n"); sys.stdout.flush()


# ============================== HTTP ==============================
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOOPBACK_NAMES = {"127.0.0.1", "::1", "localhost"}
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
MAX_BODY = 64 * 1024
CFG = {"tokens": [], "rate": 120, "fail_limit": 10, "allowed_hosts": set(), "allowed_origins": set(),
       "max_conns": 32}
_state_lock = threading.Lock()
_hits, _fails = {}, {}
_conn_sem = threading.BoundedSemaphore(32)


def _is_loopback(host):
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _load_tokens():
    path = os.environ.get("LWEB_TOKEN_FILE")
    raw = ""
    if path:
        st = os.stat(path)
        if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            sys.exit("Refusing to start: LWEB_TOKEN_FILE must not be readable by group or others (chmod 600).")
        with open(path) as f:
            raw = f.read()
    else:
        raw = os.environ.pop("LWEB_TOKEN", "")      # drop it from the environment once read
    toks = [t.strip() for t in raw.splitlines() if t.strip() and not t.startswith("#")]
    for t in toks:
        if len(t) < 32:
            sys.exit("Refusing to start: every token must be at least 32 characters.")
    return [t.encode() for t in toks]


def _check_token(given: bytes) -> bool:
    match = False
    for t in CFG["tokens"]:            # compare against all, constant time, no early exit
        match |= hmac.compare_digest(given, t)
    return match


def _bucket(d, key, window, now):
    q = [t for t in d.get(key, ()) if now - t < window]
    if q: d[key] = q
    else: d.pop(key, None)
    return q


def _prune(now):
    if len(_hits) + len(_fails) > 10000:
        for d, w in ((_hits, 60), (_fails, 900)):
            for k in list(d):
                _bucket(d, k, w, now)


class H(BaseHTTPRequestHandler):
    server_version = "lweb"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 10

    def log_message(self, fmt, *args):
        path = self.path.split("?", 1)[0][:64] if isinstance(getattr(self, "path", None), str) else "-"
        code = args[1] if len(args) > 1 else "-"
        sys.stderr.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {self.client_address[0]} "
                         f"{getattr(self, 'command', '-')} {path} {code}\n")

    def log_error(self, fmt, *args):
        pass

    def _send(self, code, body=None, extra=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _host_origin_ok(self):
        host = (self.headers.get("Host") or "").lower()
        if host not in CFG["allowed_hosts"]:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.lower() in CFG["allowed_origins"]

    def _gate(self):
        if "?" in self.path or "#" in self.path:
            self._send(400, {"error": "query strings are not accepted"}); return False
        if not self._host_origin_ok():
            self._send(403, {"error": "host or origin not allowed"}); return False
        return True

    def do_GET(self):
        if not self._gate(): return
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/mcp":
            return self._send(405, None, {"Allow": "POST"})
        self._send(404, {"error": "not found"})

    def do_DELETE(self):
        self._send(405, None, {"Allow": "POST"})
    do_PUT = do_PATCH = do_DELETE

    def do_POST(self):
        if not self._gate(): return
        if self.path != "/mcp":
            return self._send(404, {"error": "not found"})
        ip = self.client_address[0]
        now = time.time()
        with _state_lock:
            _prune(now)
            if len(_bucket(_fails, ip, 900, now)) >= CFG["fail_limit"]:
                return self._send(429, {"error": "too many failed attempts"}, {"Retry-After": "900"})
            hits = _bucket(_hits, ip, 60, now)
            if len(hits) >= CFG["rate"]:
                return self._send(429, {"error": "rate limited"}, {"Retry-After": "60"})
            _hits.setdefault(ip, []).append(now)
        if CFG["tokens"]:
            h = self.headers.get("Authorization", "")
            if not (h.startswith("Bearer ") and _check_token(h[7:].strip().encode())):
                with _state_lock:
                    _fails.setdefault(ip, []).append(now)
                return self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"})
        if self.headers.get("Transfer-Encoding"):
            return self._send(411, {"error": "Content-Length required"})
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return self._send(415, {"error": "Content-Type must be application/json"})
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, {"error": "Content-Length required"})
        if n <= 0 or n > MAX_BODY:
            return self._send(413 if n > MAX_BODY else 400, {"error": "bad body size"})
        try:
            msg = _loads(self.rfile.read(n))
        except Exception:
            return self._send(400, {"jsonrpc": "2.0", "id": None,
                                    "error": {"code": -32700, "message": "parse error"}})
        r = handle_any(msg)
        return self._send(202) if r is None else self._send(200, r)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def process_request(self, request, client_address):
        if not _conn_sem.acquire(blocking=False):
            try: request.close()
            finally: return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            _conn_sem.release()

    def handle_error(self, request, client_address):
        pass                                  # never print tracebacks


def main_http(a):
    global _conn_sem
    host = a.host
    loop = _is_loopback(host)
    if host in ("0.0.0.0", "::", "") and not a.allow_plaintext:
        sys.exit("Refusing to start: binding every interface needs --allow-plaintext (container use) "
                 "or a specific private address.")
    CFG["tokens"] = _load_tokens()
    if a.open:
        if not loop:
            sys.exit("Refusing to start: --open (no token) only runs on a loopback address.")
        CFG["tokens"] = []
    elif not CFG["tokens"]:
        sys.exit("Refusing to start: set LWEB_TOKEN_FILE (preferred) or LWEB_TOKEN.")
    tls = bool(a.tls_cert and a.tls_key)
    if not loop and not tls and not a.allow_plaintext:
        try:
            ts = ipaddress.ip_address(host) in TAILSCALE_NET
        except ValueError:
            ts = False
        if not ts:
            sys.exit("Refusing to start: a non-loopback bind needs --tls-cert/--tls-key, a Tailscale "
                     "100.64.0.0/10 address, or --allow-plaintext.")
    CFG["rate"], CFG["max_conns"] = a.rate, a.max_conns
    _conn_sem = threading.BoundedSemaphore(a.max_conns)
    names = {f"127.0.0.1:{a.port}", f"localhost:{a.port}", f"[::1]:{a.port}"}
    if not loop and host not in ("0.0.0.0", "::"):
        names.add(f"{host}:{a.port}")
    names |= {h.lower() for h in a.allow_host}
    CFG["allowed_hosts"] = names | {n.rsplit(":", 1)[0] for n in a.allow_host}
    scheme = "https" if tls else "http"
    CFG["allowed_origins"] = {f"{scheme}://{n}" for n in CFG["allowed_hosts"]} | \
                             {o.lower() for o in a.allow_origin}
    srv = Server((host, a.port), H)
    if tls:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(a.tls_cert, a.tls_key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    sys.stderr.write(f"lweb MCP {VERSION} on {scheme}://{host}:{a.port}/mcp  "
                     f"(auth: {'token' if CFG['tokens'] else 'OPEN, loopback only'}; "
                     f"{len(CFG['tokens'])} token(s))\n")
    if not loop:
        sys.stderr.write("NOTE: reachable from other machines on this interface.\n")
    srv.serve_forever()


def main():
    import argparse
    ap = argparse.ArgumentParser(description="L-Web MCP server v2")
    ap.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--open", action="store_true", help="no token; loopback only, for local testing")
    ap.add_argument("--tls-cert"); ap.add_argument("--tls-key")
    ap.add_argument("--allow-plaintext", action="store_true",
                    help="allow plain HTTP on a non-loopback bind (e.g. inside a container "
                         "published only to 127.0.0.1)")
    ap.add_argument("--allow-host", action="append", default=[],
                    help="extra Host header value to accept, e.g. mcp.example.com")
    ap.add_argument("--allow-origin", action="append", default=[],
                    help="extra Origin to accept, e.g. https://app.example.com")
    ap.add_argument("--rate", type=int, default=120, help="requests per minute per IP")
    ap.add_argument("--max-conns", type=int, default=32)
    a = ap.parse_args()
    if a.http:
        main_http(a)
    else:
        main_stdio()


if __name__ == "__main__":
    main()
