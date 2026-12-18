"""Loopback-only, read-only JSON-RPC inspection API for PBTC V2 testnet state.

This interface deliberately exposes no mining, wallet, transaction submission,
peer management, or state mutation methods. It is an operator/debugging API,
not a production public RPC service.
"""
from __future__ import annotations

import ipaddress
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .v2_state_db import V2StateDB

MAX_REQUEST_BYTES = 1_048_576


class V2RPCError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def dispatch(db: V2StateDB, method: str, params: Any) -> Any:
    if not isinstance(params, list):
        raise V2RPCError(-32602, "params must be an array")
    if method == "getblockcount":
        if params:
            raise V2RPCError(-32602, "getblockcount takes no parameters")
        return db.tip()["height"]
    if method == "getbestblockhash":
        if params:
            raise V2RPCError(-32602, "getbestblockhash takes no parameters")
        return db.tip()["hash"]
    if method == "getchaintip":
        if params:
            raise V2RPCError(-32602, "getchaintip takes no parameters")
        tip = db.tip()
        return {"height": tip["height"], "hash": tip["hash"],
                "chainwork": str(tip["chainwork"]), "utxo_count": db.utxo_count()}
    if method == "getblockhash":
        if len(params) != 1 or not isinstance(params[0], int) or isinstance(params[0], bool):
            raise V2RPCError(-32602, "getblockhash expects one integer height")
        result = db.get_block_hash(params[0])
        if result is None:
            raise V2RPCError(-8, "block height not found")
        return result
    if method == "getblock":
        if len(params) != 1 or not isinstance(params[0], int) or isinstance(params[0], bool):
            raise V2RPCError(-32602, "getblock expects one integer height")
        raw = db.get_block(params[0])
        if raw is None:
            raise V2RPCError(-8, "block height not found")
        return raw.hex()
    if method == "gettxout":
        if (len(params) != 2 or not isinstance(params[0], str) or
                not isinstance(params[1], int) or isinstance(params[1], bool) or params[1] < 0):
            raise V2RPCError(-32602, "gettxout expects txid and non-negative vout")
        if len(params[0]) != 64:
            raise V2RPCError(-32602, "txid must be 32-byte hexadecimal")
        try:
            bytes.fromhex(params[0])
        except ValueError as exc:
            raise V2RPCError(-32602, "txid must be 32-byte hexadecimal") from exc
        result = db.get_utxo(params[0], params[1])
        return result
    if method == "getutxocount":
        if params:
            raise V2RPCError(-32602, "getutxocount takes no parameters")
        return db.utxo_count()
    if method == "auditstate":
        if params:
            raise V2RPCError(-32602, "auditstate takes no parameters")
        return db.audit()
    raise V2RPCError(-32601, "method not found")


def make_handler(datadir: str | Path):
    db = V2StateDB(Path(datadir) / "v2_state.sqlite")

    class Handler(BaseHTTPRequestHandler):
        server_version = "PBTC-V2-RPC/0.1"

        def log_message(self, fmt, *args):
            # Avoid logging request bodies or arbitrary client-supplied values.
            return

        def _send(self, status: int, payload: dict):
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(405, {"error": "POST required"})

        def do_POST(self):
            if self.path != "/":
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_REQUEST_BYTES:
                self._send(413, {"error": "invalid request size"})
                return
            try:
                request = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                    raise V2RPCError(-32600, "invalid JSON-RPC request")
                request_id = request.get("id")
                method = request.get("method")
                if not isinstance(method, str):
                    raise V2RPCError(-32600, "method must be a string")
                result = dispatch(db, method, request.get("params", []))
                self._send(200, {"jsonrpc": "2.0", "id": request_id, "result": result})
            except V2RPCError as exc:
                self._send(200, {"jsonrpc": "2.0", "id": locals().get("request_id"),
                                 "error": {"code": exc.code, "message": exc.message}})
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send(400, {"error": "malformed JSON"})
            except Exception:
                self._send(500, {"error": "internal error"})

    return Handler


def serve_v2_rpc(datadir: str | Path, host: str = "127.0.0.1", port: int = 18446):
    if not _is_loopback(host):
        raise ValueError("V2 inspection RPC may bind only to a loopback address")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    server = ThreadingHTTPServer((host, port), make_handler(datadir))
    print(f"PBTC V2 read-only RPC listening on http://{host}:{server.server_port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
