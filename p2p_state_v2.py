"""Direct P2P block exchange for PBTC V2 engineering testnet.

This module connects the experimental BlockV2/V2StateDB path to a bounded
TCP transport. It is append-only: no fork database, reorg, peer discovery,
identity authentication, encryption, or finalized difficulty schedule.
"""
from __future__ import annotations

import json
import socket
import socketserver
import struct
import threading
import time
from dataclasses import dataclass

from .consensus_v2 import BlockV2
from .v2_state_db import V2StateDB, V2StateError

NETWORK_ID = "PBTC-ENGINEERING-TESTNET-V2"
PROTOCOL_VERSION = 1
MAX_FRAME = 8_000_000
MAX_BLOCKS = 8


class P2PStateError(ValueError):
    pass


def _read_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise ConnectionError("peer closed connection")
        data.extend(part)
    return bytes(data)


def _send(sock: socket.socket, obj: dict) -> None:
    envelope = {"network": NETWORK_ID, "version": PROTOCOL_VERSION, **obj}
    payload = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()
    if not payload or len(payload) > MAX_FRAME:
        raise P2PStateError("message exceeds frame limit")
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def _recv(sock: socket.socket) -> dict:
    size = struct.unpack(">I", _read_exact(sock, 4))[0]
    if size < 2 or size > MAX_FRAME:
        raise P2PStateError("invalid frame length")
    try:
        value = json.loads(_read_exact(sock, size).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise P2PStateError("invalid JSON message") from exc
    if not isinstance(value, dict):
        raise P2PStateError("message must be a JSON object")
    if value.get("network") != NETWORK_ID or value.get("version") != PROTOCOL_VERSION:
        raise P2PStateError("network or protocol version mismatch")
    return value


def _median_time_past(db: V2StateDB) -> int:
    tip = db.tip()["height"]
    if tip == 0:
        return 0
    times = []
    for height in range(max(1, tip - 10), tip + 1):
        raw = db.get_block(height)
        if raw is None:
            raise P2PStateError("local block history is incomplete")
        times.append(BlockV2.deserialize(raw).header.timestamp)
    return sorted(times)[len(times) // 2]


@dataclass
class P2PStateConfig:
    host: str = "127.0.0.1"
    port: int = 18447
    timeout: float = 5.0
    expected_bits: int = 0x207fffff
    coinbase_maturity: int = 100


class P2PStateNode:
    def __init__(self, db: V2StateDB, config: P2PStateConfig | None = None):
        if not isinstance(db, V2StateDB):
            raise TypeError("db must be V2StateDB")
        self.db = db
        self.config = config or P2PStateConfig()
        self.server = None
        self.thread = None

    def _dispatch(self, msg: dict) -> dict:
        cmd = msg.get("cmd")
        if cmd == "hello":
            tip = self.db.tip()
            return {"ok": True, "network": NETWORK_ID, "version": PROTOCOL_VERSION,
                    "height": tip["height"], "tip": tip["hash"],
                    "chainwork": str(tip["chainwork"])}
        if cmd == "get_blocks":
            start = msg.get("start_height")
            if isinstance(start, bool) or not isinstance(start, int) or start < 1:
                raise P2PStateError("start_height must be a positive integer")
            tip = self.db.tip()["height"]
            blocks = []
            for height in range(start, min(tip + 1, start + MAX_BLOCKS)):
                raw = self.db.get_block(height)
                if raw is None:
                    raise P2PStateError("requested block is missing")
                blocks.append(raw.hex())
            return {"ok": True, "blocks": blocks,
                    "next_height": start + len(blocks), "tip_height": tip}
        if cmd == "submit_block":
            encoded = msg.get("block")
            if not isinstance(encoded, str) or len(encoded) > MAX_FRAME * 2:
                raise P2PStateError("invalid block payload")
            try:
                block = BlockV2.deserialize(bytes.fromhex(encoded))
            except Exception as exc:
                raise P2PStateError(f"invalid V2 block encoding: {exc}") from exc
            height = self.db.tip()["height"] + 1
            result = self.db.connect_block(
                block, height=height, expected_bits=self.config.expected_bits,
                median_time_past=_median_time_past(self.db),
                coinbase_maturity=self.config.coinbase_maturity)
            return {"ok": True, "height": result["height"],
                    "hash": result["hash"], "chainwork": str(result["chainwork"])}
        if cmd == "status":
            return {"ok": True, **self.db.audit()}
        raise P2PStateError("unknown command")

    def start(self):
        node = self
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(node.config.timeout)
                try:
                    msg = _recv(self.request)
                    result = node._dispatch(msg)
                    _send(self.request, result)
                except Exception as exc:
                    try:
                        _send(self.request, {"ok": False, "error": str(exc)[:240]})
                    except Exception:
                        pass
        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True
        self.server = Server((self.config.host, self.config.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self.server.server_address

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def request(peer: tuple[str, int], cmd: str, *, timeout: float = 5.0, **fields) -> dict:
    with socket.create_connection(peer, timeout=timeout) as sock:
        sock.settimeout(timeout)
        _send(sock, {"network": NETWORK_ID, "version": PROTOCOL_VERSION,
                     "cmd": cmd, **fields})
        response = _recv(sock)
    if not response.get("ok"):
        raise P2PStateError(response.get("error", "peer rejected request"))
    return response


def sync_v2_from_peer(db: V2StateDB, peer: tuple[str, int], *, expected_bits: int,
                      coinbase_maturity: int = 100, timeout: float = 5.0) -> int:
    """Append peer blocks in order; every block is independently consensus-validated."""
    hello = request(peer, "hello", timeout=timeout)
    remote_height = hello.get("height")
    if isinstance(remote_height, bool) or not isinstance(remote_height, int) or remote_height < 0:
        raise P2PStateError("peer returned invalid height")
    local_tip = db.tip()
    start = local_tip["height"] + 1
    if remote_height < local_tip["height"]:
        return 0
    if remote_height == local_tip["height"]:
        if hello.get("tip") != local_tip["hash"]:
            raise P2PStateError("peer has a different chain at the same height; fork choice is not implemented")
        return 0
    added = 0
    while start <= remote_height:
        response = request(peer, "get_blocks", timeout=timeout, start_height=start)
        payloads = response.get("blocks")
        if not isinstance(payloads, list) or not payloads or len(payloads) > MAX_BLOCKS:
            raise P2PStateError("peer returned an empty or invalid block batch")
        for payload in payloads:
            if not isinstance(payload, str):
                raise P2PStateError("peer block must be hexadecimal text")
            try:
                block = BlockV2.deserialize(bytes.fromhex(payload))
            except Exception as exc:
                raise P2PStateError(f"peer sent malformed block: {exc}") from exc
            height = db.tip()["height"] + 1
            db.connect_block(block, height=height, expected_bits=expected_bits,
                             median_time_past=_median_time_past(db),
                             coinbase_maturity=coinbase_maturity)
            added += 1
            start += 1
        if response.get("next_height") != start:
            raise P2PStateError("peer next_height does not match received blocks")
    final_tip = db.tip()
    if final_tip["height"] != remote_height:
        raise P2PStateError("synchronization ended before advertised peer height")
    if final_tip["hash"] != hello.get("tip"):
        raise P2PStateError("downloaded chain tip does not match peer handshake")
    return added
