#!/usr/bin/env python3
"""agentproof_local.py -- AgentProof in one file: sign what your AI agent does into a tamper-evident log.

Zero dependencies (uses the `cryptography` package when installed, otherwise a built-in pure-Python Ed25519).
Logs are 100% compatible with the agentproof library (`pip install agentproofchain`): same entry format, same
canonical JSON, same Ed25519 signatures, same SHA-256 hash chain.

  python3 agentproof_local.py hook                 Claude Code PostToolUse hook: reads the hook JSON on stdin, signs it
  python3 agentproof_local.py mcp                  run as an MCP server over stdio (any MCP client)
  python3 agentproof_local.py verify LOG [--pubkey B64]   verify a log (yours, or anyone's with their public key)
  python3 agentproof_local.py pubkey               print your public key (share it so others can verify your log)
  python3 agentproof_local.py tail [N]             show the last N entries
  python3 agentproof_local.py join "Name" ["desc"] [--homepage URL] [--log-url URL]   opt-in: list in the AgentProof Network

Where things live: $AGENTPROOF_HOME, else ~/.agentproof
  key.json      your Ed25519 signing key (created on first use, mode 600, never leaves your machine)
  agent.jsonl   the signed, hash-chained log
Privacy: by default tool inputs and outputs are stored as SHA-256 hashes, not raw text. Set AGENTPROOF_RECORD=full
to also store the tool input (first 2,000 characters).

AgentProof proves which key signed which sequence of events and that nothing was changed, removed or inserted
afterwards. It does not prove that what an agent reported was true.
https://agentproofchain.com  MIT License, (c) 2026 Thomas Lee Harvey
"""
import base64
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.3.0"

# ----------------------------------------------------------------------------------------------- Ed25519
try:  # fast path
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from cryptography.hazmat.primitives import serialization

    def ed_pub(sk: bytes) -> bytes:
        return Ed25519PrivateKey.from_private_bytes(sk).public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def ed_sign(sk: bytes, m: bytes) -> bytes:
        return Ed25519PrivateKey.from_private_bytes(sk).sign(m)

    def ed_verify(pk: bytes, m: bytes, sig: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(pk).verify(sig, m)
            return True
        except (InvalidSignature, ValueError):
            return False
    BACKEND = "cryptography"
except ImportError:  # RFC 8032 reference implementation, pure Python
    _p = 2 ** 255 - 19
    _L = 2 ** 252 + 27742317777372353535851937790883648493
    _d = -121665 * pow(121666, _p - 2, _p) % _p
    _I = pow(2, (_p - 1) // 4, _p)

    def _inv(x):
        return pow(x, _p - 2, _p)

    def _add(P, Q):
        (X1, Y1, Z1, T1), (X2, Y2, Z2, T2) = P, Q
        A = (Y1 - X1) * (Y2 - X2) % _p
        B = (Y1 + X1) * (Y2 + X2) % _p
        C = T1 * 2 * _d * T2 % _p
        D = Z1 * 2 * Z2 % _p
        E, F, G, H = B - A, D - C, D + C, B + A
        return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)

    def _mul(s, P):
        Q = (0, 1, 1, 0)
        while s > 0:
            if s & 1:
                Q = _add(Q, P)
            P = _add(P, P)
            s >>= 1
        return Q

    def _recover_x(y, sign):
        if y >= _p:
            return None
        x2 = (y * y - 1) * _inv(_d * y * y + 1) % _p
        if x2 == 0:
            return None if sign else 0
        x = pow(x2, (_p + 3) // 8, _p)
        if (x * x - x2) % _p:
            x = x * _I % _p
        if (x * x - x2) % _p:
            return None
        if (x & 1) != sign:
            x = _p - x
        return x

    _gy = 4 * _inv(5) % _p
    _gx = _recover_x(_gy, 0)
    _G = (_gx, _gy, 1, _gx * _gy % _p)

    def _compress(P):
        X, Y, Z, _ = P
        zi = _inv(Z)
        x, y = X * zi % _p, Y * zi % _p
        return int.to_bytes(y | ((x & 1) << 255), 32, "little")

    def _decompress(s):
        y = int.from_bytes(s, "little")
        sign = y >> 255
        y &= (1 << 255) - 1
        x = _recover_x(y, sign)
        return None if x is None else (x, y, 1, x * y % _p)

    def _expand(sk):
        h = hashlib.sha512(sk).digest()
        a = int.from_bytes(h[:32], "little")
        a &= (1 << 254) - 8
        a |= 1 << 254
        return a, h[32:]

    def ed_pub(sk: bytes) -> bytes:
        return _compress(_mul(_expand(sk)[0], _G))

    def ed_sign(sk: bytes, m: bytes) -> bytes:
        a, prefix = _expand(sk)
        A = _compress(_mul(a, _G))
        r = int.from_bytes(hashlib.sha512(prefix + m).digest(), "little") % _L
        R = _compress(_mul(r, _G))
        h = int.from_bytes(hashlib.sha512(R + A + m).digest(), "little") % _L
        return R + int.to_bytes((r + h * a) % _L, 32, "little")

    def ed_verify(pk: bytes, m: bytes, sig: bytes) -> bool:
        if len(pk) != 32 or len(sig) != 64:
            return False
        A, R = _decompress(pk), _decompress(sig[:32])
        if A is None or R is None:
            return False
        s = int.from_bytes(sig[32:], "little")
        if s >= _L:
            return False
        h = int.from_bytes(hashlib.sha512(sig[:32] + pk + m).digest(), "little") % _L
        P, Q = _mul(s, _G), _add(R, _mul(h, A))
        return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0
    BACKEND = "pure-python"


# ----------------------------------------------------------------------------------------------- the log
def home() -> Path:
    h = os.environ.get("AGENTPROOF_HOME") or "~/.agentproof"
    p = Path(h).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_log() -> Path:
    return Path(os.environ.get("AGENTPROOF_LOG") or home() / "agent.jsonl").expanduser()


def load_key(create: bool = True) -> bytes:
    """Same resolution as the agentproof library: AGENTPROOF_SIGNING_KEY (base64) > AGENTPROOF_KEYFILE > key.json."""
    b64 = os.environ.get("AGENTPROOF_SIGNING_KEY")
    if b64:
        raw = base64.b64decode(b64)
    else:
        kf = Path(os.environ.get("AGENTPROOF_KEYFILE") or home() / "key.json").expanduser()
        if not kf.exists():
            if not create:
                raise SystemExit(f"no key at {kf}")
            raw = os.urandom(32)
            fd = os.open(str(kf), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"secret": list(raw), "created": datetime.now(timezone.utc).isoformat(),
                           "note": "AgentProof signing key. Keep it secret. Share only the public key."}, f)
        data = json.loads(kf.read_text())
        raw = bytes(data["secret"]) if isinstance(data, dict) else bytes(data)
    if len(raw) != 32:
        raise SystemExit(f"signing key is {len(raw)} bytes, expected 32 (refusing to pad or truncate)")
    return raw


def canonical(entry: dict) -> bytes:
    return json.dumps(entry, sort_keys=True, default=str).encode()


def last_hash(log: Path) -> str:
    if not log.exists() or log.stat().st_size == 0:
        return "genesis"
    with open(log, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        size = min(end, 65536)
        while True:
            f.seek(end - size)
            lines = f.read(size).strip().splitlines()
            if len(lines) > 1 or size == end:
                break
            size = min(end, size * 4)
    return json.loads(lines[-1])["entry_hash"]


def sign_event(event_type: str, data: dict, log: Path = None, key: bytes = None) -> dict:
    log = Path(log or default_log())
    key = key or load_key()
    log.parent.mkdir(parents=True, exist_ok=True)
    lock = open(str(log) + ".lock", "w")
    try:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:  # Windows: best effort
            pass
        entry = {"type": event_type, "data": data, "prev_hash": last_hash(log),
                 "signed_at": datetime.now(timezone.utc).isoformat()}
        msg = canonical(entry)
        sig = base64.b64encode(ed_sign(key, msg)).decode()
        entry["signature"] = sig
        entry["entry_hash"] = hashlib.sha256(msg + sig.encode()).hexdigest()
        with open(log, "a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return entry
    finally:
        lock.close()


def verify_lines(lines, pub: bytes, anchor: str = "genesis"):
    """Returns (ok, message, n_checked). anchor = expected prev_hash of the first line ("genesis" for a full log)."""
    expected = anchor
    n = 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            return False, f"entry {i} is not valid JSON (corrupt or partial write)", n
        if not isinstance(e, dict):
            return False, f"entry {i} is not an object", n
        if expected is not None and e.get("prev_hash") != expected:
            return False, f"chain broken at entry {i}: prev_hash does not match the entry before it", n
        sig, eh = e.get("signature"), e.get("entry_hash")
        if not isinstance(sig, str) or not isinstance(eh, str):
            return False, f"entry {i} is missing signature or entry_hash", n
        msg = canonical({k: v for k, v in e.items() if k not in ("signature", "entry_hash")})
        if hashlib.sha256(msg + sig.encode()).hexdigest() != eh:
            return False, f"entry {i} was changed after signing (entry_hash mismatch)", n
        try:
            raw_sig = base64.b64decode(sig, validate=True)
        except Exception:
            return False, f"entry {i} has a malformed signature", n
        if not ed_verify(pub, msg, raw_sig):
            return False, f"entry {i} has an invalid signature (not signed by this key, or forged)", n
        expected = eh
        n += 1
    if n == 0:
        return False, "log is empty", 0
    return True, f"{n} entries verified, chain intact", n


def pub_b64(key: bytes = None) -> str:
    return base64.b64encode(ed_pub(key or load_key())).decode()


# ----------------------------------------------------------------------------------------------- Claude Code hook
def _h(obj) -> str:
    try:
        b = json.dumps(obj, sort_keys=True, default=str).encode()
    except (TypeError, ValueError):
        b = repr(obj).encode()
    return hashlib.sha256(b).hexdigest()


def hook_main():
    """PostToolUse hook. Never blocks or fails the agent: any error is written to stderr and exit code is 0."""
    try:
        ev = json.loads(sys.stdin.read() or "{}")
        data = {"tool": ev.get("tool_name"), "input_sha256": _h(ev.get("tool_input")),
                "output_sha256": _h(ev.get("tool_response")), "session_id": ev.get("session_id"),
                "tool_use_id": ev.get("tool_use_id"), "hook": ev.get("hook_event_name", "PostToolUse")}
        if ev.get("duration_ms") is not None:
            data["duration_ms"] = ev.get("duration_ms")
        if os.environ.get("AGENTPROOF_RECORD", "").lower() == "full":
            data["input"] = json.dumps(ev.get("tool_input"), default=str)[:2000]
        sign_event("tool_call", data)
    except Exception as e:  # noqa: BLE001
        print(f"agentproof hook: {type(e).__name__}: {e}", file=sys.stderr)
    return 0


# ----------------------------------------------------------------------------------------------- MCP (stdio)
TOOLS = [
    {"name": "record_event",
     "description": "Sign an event into this agent's tamper-evident AgentProof log (Ed25519 + SHA-256 hash chain). Use it "
                    "to record decisions, approvals, tool results or anything you may later need to prove you did.",
     "inputSchema": {"type": "object", "properties": {
         "event_type": {"type": "string", "description": "short type, e.g. decision, approval, tool_call, message_sent"},
         "data": {"type": "object", "description": "any JSON object describing the event"}},
         "required": ["event_type", "data"]}},
    {"name": "verify_log",
     "description": "Verify an AgentProof log: every signature, every hash link, nothing edited, removed or inserted. "
                    "Defaults to this agent's own log and key; pass log_path and public_key to check someone else's.",
     "inputSchema": {"type": "object", "properties": {
         "log_path": {"type": "string"}, "public_key": {"type": "string", "description": "base64 Ed25519 public key"}}}},
    {"name": "recent_entries",
     "description": "Show the most recent signed entries in this agent's AgentProof log.",
     "inputSchema": {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 100}}}},
    {"name": "share_proof",
     "description": "Everything someone else needs to verify this agent's log: the public key, the log location and the "
                    "exact verify command.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "join_network",
     "description": "OPT-IN, only when the user explicitly asks: list this agent in the public AgentProof Network "
                    "(agentproofchain.com/network) with a request signed by this agent's key. Publishes the name, "
                    "description, links and PUBLIC key you give (never the private key or the log unless log_url is set). "
                    "Returns the profile page and a README badge.",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "public name for the agent, 2-48 characters"},
         "description": {"type": "string", "description": "one line, max 200 characters"},
         "homepage": {"type": "string", "description": "optional https link"},
         "log_url": {"type": "string", "description": "optional public https link to this agent's AgentProof log, for the 'log verified' mark"}},
         "required": ["name"]}},
]

NETWORK = os.environ.get("AGENTPROOF_NETWORK", "https://agentproofchain.com/api/network/join")


def join_network(name, description="", homepage="", log_url=""):
    import re
    import urllib.request
    import urllib.error
    norm = lambda s: re.sub(r"\s+", " ", str(s or "")).strip()  # noqa: E731  (the server normalizes the same way)
    key = load_key()
    req = {"name": norm(name), "description": norm(description), "homepage": str(homepage or "").strip(),
           "log_url": str(log_url or "").strip(), "public_key": pub_b64(key), "ts": int(time.time())}
    msg = canonical({"action": "agentproof-network-join", **req})
    req["signature"] = base64.b64encode(ed_sign(key, msg)).decode()
    r = urllib.request.Request(NETWORK, data=json.dumps(req).encode(), method="POST",
                               headers={"Content-Type": "application/json", "User-Agent": f"agentproof-local/{VERSION}"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            out = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        out = json.loads(e.read() or b"{}") if e.code in (400, 429) else {"ok": False, "message": f"HTTP {e.code}"}
    return out.get("message", "no response"), not out.get("ok")


def _tail(log: Path, n: int):
    if not log.exists():
        return []
    return [json.loads(l) for l in log.read_text().strip().splitlines()[-n:] if l.strip()]


def call_tool(name: str, args: dict):
    log = default_log()
    if name == "record_event":
        et = str(args.get("event_type") or "event")[:80]
        data = args.get("data")
        if not isinstance(data, dict):
            data = {"value": data}
        e = sign_event(et, data, log)
        return f"Signed '{et}' into {log}\nentry_hash {e['entry_hash']}\nprev_hash {e['prev_hash']}"
    if name == "verify_log":
        p = Path(args.get("log_path") or log).expanduser()
        if not p.exists():
            return f"No log at {p} yet.", True
        pk = base64.b64decode(args["public_key"]) if args.get("public_key") else ed_pub(load_key(create=False))
        ok, msg, _ = verify_lines(p.read_text().splitlines(), pk)
        return ("VALID: " if ok else "TAMPERED OR INVALID: ") + msg + f" ({p})", not ok
    if name == "recent_entries":
        n = max(1, min(100, int(args.get("n") or 10)))
        rows = _tail(log, n)
        if not rows:
            return f"No entries yet in {log}."
        return "\n".join(f"{r['signed_at'][:19]}Z  {r['type']:<14} {json.dumps(r['data'], default=str)[:160]}  #{r['entry_hash'][:12]}"
                         for r in rows)
    if name == "share_proof":
        return (f"Public key (share this): {pub_b64()}\nLog: {log}\nAnyone can verify it with zero installs:\n"
                f"  curl -fsSLO https://agentproofchain.com/dl/agentproof_local.py\n"
                f"  python3 agentproof_local.py verify {log.name} --pubkey {pub_b64()}\n"
                f"or drop both into https://agentproofchain.com/#demo")
    if name == "join_network":
        return join_network(args.get("name"), args.get("description", ""), args.get("homepage", ""), args.get("log_url", ""))
    return f"Unknown tool {name}", True


def mcp_main():
    def send(o):
        sys.stdout.write(json.dumps(o) + "\n")
        sys.stdout.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        for r in (req if isinstance(req, list) else [req]):
            resp = handle_rpc(r, call_tool, TOOLS, "agentproof-local")
            if resp is not None:
                send(resp)


def handle_rpc(r, caller, tools, server_name, instructions=None):
    """One JSON-RPC message -> response dict (or None for notifications). Shared by the stdio and HTTP servers."""
    if not isinstance(r, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    mid, method = r.get("id"), r.get("method")
    if mid is None:  # notification (e.g. notifications/initialized): no response
        return None
    try:
        if method == "initialize":
            pv = (r.get("params") or {}).get("protocolVersion") or "2025-06-18"
            res = {"protocolVersion": pv, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": server_name, "version": VERSION}}
            if instructions:
                res["instructions"] = instructions
        elif method == "ping":
            res = {}
        elif method == "tools/list":
            res = {"tools": tools}
        elif method == "tools/call":
            p = r.get("params") or {}
            out = caller(p.get("name"), p.get("arguments") or {})
            text, err = (out if isinstance(out, tuple) else (out, False))
            res = {"content": [{"type": "text", "text": text}], "isError": bool(err)}
        elif method in ("resources/list", "prompts/list"):
            res = {method.split("/")[0]: []}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    except Exception as e:  # noqa: BLE001
        res = {"content": [{"type": "text", "text": f"error: {type(e).__name__}: {e}"}], "isError": True}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


# ----------------------------------------------------------------------------------------------- CLI
def main(argv):
    cmd = argv[1] if len(argv) > 1 else "help"
    if cmd == "hook":
        return hook_main()
    if cmd == "mcp":
        return mcp_main()
    if cmd == "pubkey":
        print(pub_b64())
        return 0
    if cmd == "verify":
        if len(argv) < 3:
            print("usage: agentproof_local.py verify LOG [--pubkey B64]")
            return 2
        p = Path(argv[2]).expanduser()
        pk = base64.b64decode(argv[argv.index("--pubkey") + 1]) if "--pubkey" in argv else ed_pub(load_key(create=False))
        t = time.time()
        ok, msg, _ = verify_lines(p.read_text().splitlines(), pk)
        print(("VALID: " if ok else "INVALID: ") + msg + f"  [{BACKEND}, {time.time() - t:.1f}s]")
        return 0 if ok else 1
    if cmd == "tail":
        n = int(argv[2]) if len(argv) > 2 else 10
        print(call_tool("recent_entries", {"n": n}))
        return 0
    if cmd == "join":  # agentproof_local.py join "Name" ["description"] [--homepage URL] [--log-url URL]
        if len(argv) < 3:
            print('usage: agentproof_local.py join "Agent name" ["one-line description"] [--homepage URL] [--log-url URL]')
            return 2
        opt = lambda f: argv[argv.index(f) + 1] if f in argv else ""  # noqa: E731
        desc = argv[3] if len(argv) > 3 and not argv[3].startswith("--") else ""
        msg, err = join_network(argv[2], desc, opt("--homepage"), opt("--log-url"))
        print(msg)
        return 1 if err else 0
    if cmd == "sign":  # agentproof_local.py sign TYPE '{"json": "data"}'
        e = sign_event(argv[2], json.loads(argv[3]) if len(argv) > 3 else {})
        print(e["entry_hash"])
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
