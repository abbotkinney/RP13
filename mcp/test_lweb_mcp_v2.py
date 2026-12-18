"""Tests for lweb_mcp_v2. Run: python3 -m pytest -q test_lweb_mcp_v2.py"""
import json, os, socket, subprocess, sys, time, urllib.request, urllib.error, pathlib, ssl, tempfile
import pytest

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import lweb_mcp_v2 as m

TOKEN = "t" * 40
for _k in ("http_proxy","https_proxy","HTTP_PROXY","HTTPS_PROXY","all_proxy","ALL_PROXY"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"


def call(name, args):
    r = m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    res = r["result"]
    return json.loads(res["content"][0]["text"]), res.get("isError", False)


# ---------- codec & validation ----------
def test_rp13_roundtrip():
    out, e = call("json_to_frame", {"op": 2, "node_id": 7, "subject": 3})
    assert not e and out["wire_len"] == 25
    back, e = call("frame_to_json", {"wire_hex": out["wire_hex"]})
    assert not e and back["message"]["op_name"] == "CAPABILITY" and back["message"]["subject"] == 3


def test_rp13e_roundtrip_ref_zero():
    out, e = call("json_to_frame", {"op": 1, "node_id": 9, "extended": True, "mac": [1, 2, 3, 4, 5, 6]})
    assert not e and out["wire_len"] == 32
    back, e = call("inspect_frame", {"wire_hex": out["wire_hex"]})
    assert not e and back["kind"] == "RP13E" and "not authenticated" in back["auth"].lower()


@pytest.mark.parametrize("args,code", [
    ({"node_id": -1}, "out_of_range"), ({"node_id": 2**32}, "out_of_range"),
    ({"op": 0}, "out_of_range"), ({"ttl": 99}, "out_of_range"), ({"mod_hint": 7}, "out_of_range"),
    ({"subject": "5"}, "bad_type"), ({"param": 1.5}, "bad_type"), ({"op": True}, "bad_type"),
    ({"ref_id": 5}, "ref_id_locked"), ({"mac": [1, 2, 3]}, "bad_mac"), ({"mac": [300] * 6}, "bad_mac"),
    ({"op": 5}, "execution_needs_consent"), ({"evil": 1}, "unknown_argument"),
])
def test_encode_rejects(args, code):
    out, e = call("json_to_frame", args)
    assert e and out["error"] == code


def test_execution_with_consent():
    out, e = call("json_to_frame", {"op": 5, "subject": 9, "allow_execution": True})
    assert not e


def test_old_example_with_ref_id_rejected():
    out, e = call("inspect_frame", {"wire_hex": "01010400001234ffffffffd461050000123400ff000009000107010203040506"})
    assert e and out["error"] == "ref_id_locked"


@pytest.mark.parametrize("hexs,code", [
    ("zz", "bad_hex"), ("abc", "bad_hex"), ("00" * 5, "bad_length"), ("00" * 200, "too_long"),
])
def test_decode_rejects(hexs, code):
    out, e = call("frame_to_json", {"wire_hex": hexs})
    assert e and out["error"] == code


def test_bad_crc():
    out, _ = call("json_to_frame", {"op": 2, "node_id": 7})
    b = bytearray.fromhex(out["wire_hex"]); b[-3] ^= 1
    r, e = call("frame_to_json", {"wire_hex": b.hex()})
    assert e and r["error"] == "bad_crc"


def test_src_mismatch_rejected():
    payload = bytes([2]) + (8).to_bytes(4, "big") + bytes(7)
    raw = m.pack_frame(1, 1, 4, 7, m.BROADCAST, payload)
    r, e = call("frame_to_json", {"wire_hex": raw.hex()})
    assert e and r["error"] == "id_mismatch"


def test_fragment_and_encrypted_refused():
    payload = bytes([2]) + (7).to_bytes(4, "big") + bytes(7)
    for flag, code in ((m.FLAG_FRAGMENTED, "fragment"), (m.FLAG_PRIVATE_ENC, "encrypted")):
        r, e = call("frame_to_json", {"wire_hex": m.pack_frame(1 | flag, 1, 4, 7, m.BROADCAST, payload).hex()})
        assert e and r["error"] == code


def test_compose_never_builds_execution():
    for t in ("node 5 run action 3", "please turn on the light", "unlock door"):
        r, e = call("compose", {"text": t})
        assert e and r["error"] == "execution_needs_consent"
    r, e = call("compose", {"text": "tell node 5 I am here", "node_id": 2})
    assert not e and r["understood"] == {"opcode": "PRESENCE", "from_node": 2, "to": 5}


def test_compose_limits():
    r, e = call("compose", {"text": "x" * 281}); assert e and r["error"] == "too_long"
    r, e = call("compose", {"text": "from node 99999999999 here"})
    assert not e or r["error"] in ("out_of_range",)


def test_simulate_bounded():
    r, e = call("simulate_mesh", {"nodes": 10**9}); assert e and r["error"] == "out_of_range"
    r, e = call("simulate_mesh", {"nodes": 10, "ttl": 3}); assert not e and r["reached"] == 4


def test_internal_errors_are_generic(monkeypatch):
    monkeypatch.setitem(m.TOOLS, "describe_lweb", (lambda a: 1 / 0, "", {}))
    r, e = call("describe_lweb", {})
    assert e and r == {"error": "internal", "message": "the tool failed"}


def test_jsonrpc_shapes():
    assert m.handle([])["error"]["code"] == -32600 if isinstance(m.handle([]), dict) else True
    assert m.handle_any([{}] * 17)["error"]["message"] == "bad batch size"
    assert m.handle({"jsonrpc": "1.0", "id": 1, "method": "ping"})["error"]["code"] == -32600
    assert m.handle({"jsonrpc": "2.0", "id": {"x": 1}, "method": "ping"})["error"]["code"] == -32600
    tl = m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert all(t["annotations"]["readOnlyHint"] for t in tl) and len(tl) == 6
    with pytest.raises(ValueError):
        m._loads(b'{"a": NaN}')


def test_no_hub_import():
    src = (HERE / "lweb_mcp_v2.py").read_text()
    assert "ghost_hub" not in src.split('"""', 2)[2]


# ---------- stdio ----------
def test_stdio():
    p = subprocess.run([sys.executable, str(HERE / "lweb_mcp_v2.py")], input=(
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
        'not json\n' + "x" * 70000 + "\n"
        '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"describe_lweb","arguments":{}}}\n'),
        capture_output=True, text=True, timeout=10)
    lines = [json.loads(l) for l in p.stdout.splitlines()]
    assert lines[0]["result"]["serverInfo"]["version"] == "2.0.0"
    assert lines[1]["error"]["code"] == -32700 and lines[2]["error"]["message"] == "message too large"
    assert "L-Web" in lines[3]["result"]["content"][0]["text"]


# ---------- HTTP ----------
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start(args, env_extra=None, wait=True):
    env = dict(os.environ); env.pop("LWEB_TOKEN", None); env.pop("LWEB_TOKEN_FILE", None)
    env.update(env_extra or {})
    p = subprocess.Popen([sys.executable, str(HERE / "lweb_mcp_v2.py"), "--http", *args],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if wait:
        time.sleep(0.8)
    return p


@pytest.fixture
def server(tmp_path):
    tf = tmp_path / "tok"; tf.write_text(TOKEN + "\n" + "u" * 40 + "\n"); tf.chmod(0o600)
    port = free_port()
    p = start(["--port", str(port), "--rate", "1000"], {"LWEB_TOKEN_FILE": str(tf)})
    yield port, p
    p.terminate(); p.wait(5)


def post(port, body, headers=None, path="/mcp"):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}
    h.update(headers or {})
    h = {k: v for k, v in h.items() if v is not None}
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                                 headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def test_http_happy_and_rotation(server):
    port, _ = server
    assert post(port, PING)[0] == 200
    assert post(port, PING, {"Authorization": "Bearer " + "u" * 40})[0] == 200
    code, _, hdrs = post(port, PING)
    assert hdrs.get("Cache-Control") == "no-store" and "lweb" == hdrs.get("Server", "").strip()


def test_http_rejections(server):
    port, p = server
    assert post(port, PING, {"Authorization": None})[0] == 401
    assert post(port, PING, {"Authorization": "Bearer nope"})[0] == 401
    assert post(port, PING, path=f"/mcp?key={TOKEN}")[0] == 400
    assert post(port, PING, {"Origin": "http://evil.example"})[0] == 403
    assert post(port, PING, {"Host": "evil.example"})[0] == 403
    assert post(port, PING, {"Content-Type": "text/plain"})[0] == 415
    assert post(port, PING, path="/other")[0] == 404
    assert post(port, PING, {"Origin": f"http://127.0.0.1:{port}"})[0] == 200
    p.terminate(); _, err = p.communicate(timeout=5)
    assert TOKEN not in err and "key=" not in err and "Authorization" not in err


def test_http_fail_lockout(tmp_path):
    tf = tmp_path / "tok"; tf.write_text(TOKEN); tf.chmod(0o600)
    port = free_port(); p = start(["--port", str(port)], {"LWEB_TOKEN_FILE": str(tf)})
    try:
        for _ in range(10):
            post(port, PING, {"Authorization": "Bearer wrong"})
        assert post(port, PING)[0] == 429          # even the right token waits out the lockout
    finally:
        p.terminate(); p.wait(5)


def test_slow_client_times_out(server):
    port, _ = server
    s = socket.create_connection(("127.0.0.1", port)); s.sendall(b"POST /mcp HTTP/1.1\r\n")
    t = time.time(); s.settimeout(15)
    try:
        data = s.recv(100)
    except Exception:
        data = b""
    assert time.time() - t < 14
    s.close()


@pytest.mark.parametrize("args,env,msg", [
    (["--host", "0.0.0.0"], {"LWEB_TOKEN": TOKEN}, "binding every interface"),
    (["--host", "192.168.1.5"], {"LWEB_TOKEN": TOKEN}, "non-loopback bind needs"),
    (["--open", "--host", "0.0.0.0", "--allow-plaintext"], {}, "only runs on a loopback"),
    ([], {}, "set LWEB_TOKEN_FILE"),
    ([], {"LWEB_TOKEN": "short"}, "at least 32"),
])
def test_refuses_to_start(args, env, msg):
    p = start(["--port", str(free_port()), *args], env, wait=False)
    _, err = p.communicate(timeout=10)
    assert p.returncode != 0 and msg in err


def test_token_file_permissions(tmp_path):
    tf = tmp_path / "tok"; tf.write_text(TOKEN); tf.chmod(0o644)
    p = start(["--port", str(free_port())], {"LWEB_TOKEN_FILE": str(tf)}, wait=False)
    _, err = p.communicate(timeout=10)
    assert p.returncode != 0 and "chmod 600" in err


def test_tls(tmp_path):
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
                        "-out", str(crt), "-days", "1", "-subj", "/CN=127.0.0.1"], capture_output=True)
    if r.returncode:
        pytest.skip("openssl not available")
    port = free_port()
    p = start(["--port", str(port), "--tls-cert", str(crt), "--tls-key", str(key)], {"LWEB_TOKEN": TOKEN})
    try:
        ctx = ssl.create_default_context(cafile=str(crt)); ctx.check_hostname = False
        req = urllib.request.Request(f"https://127.0.0.1:{port}/mcp", data=json.dumps(PING).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {TOKEN}"}, method="POST")
        with urllib.request.urlopen(req, context=ctx, timeout=5) as r:
            assert r.status == 200
    finally:
        p.terminate(); p.wait(5)
