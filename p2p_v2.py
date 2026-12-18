"""Length-prefixed, bounded P2P synchronization for PBTC engineering testnet.

This protocol is append-only and testnet-only. It has no peer discovery,
transport encryption, authentication, headers-first validation, fork storage,
or chain reorganization. Do not expose it to the public Internet as Mainnet.
"""
from __future__ import annotations
import json
import socket
import socketserver
import struct
import threading
from dataclasses import dataclass

from .block import Block
from .mining import MiningCoordinator
from .transaction import Transaction
from .crypto import hash_hex
from .block import canon, target_from_bits, bits_from_target
from .consensus import POW_LIMIT, expected_bits

NETWORK_ID = "PBTC-TESTNET-V2"
PROTOCOL_VERSION = 2
MAX_FRAME = 2_000_000
MAX_BLOCKS_PER_RESPONSE = 16
MAX_HEADERS_PER_RESPONSE = 128


class ProtocolError(ValueError):
    pass


def _read_exact(sock: socket.socket, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        part = sock.recv(count - len(chunks))
        if not part:
            raise ConnectionError("peer closed connection")
        chunks.extend(part)
    return bytes(chunks)


def send_message(sock: socket.socket, message: dict) -> None:
    payload = json.dumps(message, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if not payload or len(payload) > MAX_FRAME:
        raise ProtocolError("outgoing frame exceeds limit")
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def recv_message(sock: socket.socket) -> dict:
    size = struct.unpack(">I", _read_exact(sock, 4))[0]
    if size == 0 or size > MAX_FRAME:
        raise ProtocolError("invalid frame size")
    try:
        obj = json.loads(_read_exact(sock, size).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("invalid JSON frame") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("message must be a JSON object")
    return obj


@dataclass
class P2PConfig:
    host: str = "127.0.0.1"
    port: int = 18445
    timeout: float = 5.0


class _ThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class P2PNode:
    def __init__(self, coordinator: MiningCoordinator, config: P2PConfig | None = None):
        self.coordinator = coordinator
        self.config = config or P2PConfig()
        self.server = None
        self.thread = None

    def _dispatch(self, request: dict) -> dict:
        if request.get("network") != NETWORK_ID or request.get("version") != PROTOCOL_VERSION:
            raise ProtocolError("network or protocol version mismatch")
        cmd = request.get("cmd")
        if cmd == "hello":
            return {"ok": True, "network": NETWORK_ID, "version": PROTOCOL_VERSION,
                    "height": self.coordinator.chain.height,
                    "tip": self.coordinator.chain.blocks[-1].hash()}
        if cmd == "get_blocks":
            start = request.get("start_height")
            if not isinstance(start, int) or start < 0:
                raise ProtocolError("invalid start_height")
            blocks = self.coordinator.chain.blocks[start:start + MAX_BLOCKS_PER_RESPONSE]
            return {"ok": True, "blocks": [b.to_obj() for b in blocks],
                    "next_height": start + len(blocks),
                    "tip_height": self.coordinator.chain.height}
        if cmd == "get_headers":
            locator = request.get("locator")
            if not isinstance(locator, list) or len(locator) > 128 or any(not isinstance(x, str) for x in locator):
                raise ProtocolError("invalid block locator")
            active = self.coordinator.chain.blocks
            positions = {block.hash(): i for i, block in enumerate(active)}
            common_height = next((positions[x] for x in locator if x in positions), None)
            if common_height is None:
                raise ProtocolError("no common block in locator")
            start = common_height + 1
            headers = [b.header_obj() for b in active[start:start + MAX_HEADERS_PER_RESPONSE]]
            return {"ok": True, "common_hash": active[common_height].hash(),
                    "headers": headers, "next_height": start + len(headers),
                    "tip_height": self.coordinator.chain.height}
        if cmd == "get_blocks_by_hash":
            hashes = request.get("hashes")
            if not isinstance(hashes, list) or not 1 <= len(hashes) <= MAX_BLOCKS_PER_RESPONSE or any(not isinstance(x, str) for x in hashes):
                raise ProtocolError("invalid block hash list")
            by_hash = {b.hash(): b for b in self.coordinator.chain.blocks}
            if any(h not in by_hash for h in hashes):
                raise ProtocolError("requested block is not on active chain")
            return {"ok": True, "blocks": [by_hash[h].to_obj() for h in hashes]}
        if cmd == "submit_block":
            block_obj = request.get("block")
            if not isinstance(block_obj, dict):
                raise ProtocolError("missing block object")
            self.coordinator.accept_block(Block.from_obj(block_obj))
            return {"ok": True, "height": self.coordinator.chain.height}
        if cmd == "submit_tx":
            tx_obj = request.get("transaction")
            if not isinstance(tx_obj, dict):
                raise ProtocolError("missing transaction object")
            entry = self.coordinator.submit(Transaction.from_obj(tx_obj))
            return {"ok": True, "txid": entry.txid, "fee": entry.fee}
        if cmd == "status":
            return {"ok": True, **self.coordinator.status()}
        raise ProtocolError("unknown command")

    def start(self):
        node = self
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(node.config.timeout)
                try:
                    req = recv_message(self.request)
                    try:
                        response = node._dispatch(req)
                    except Exception as exc:
                        response = {"ok": False, "error": str(exc)[:256]}
                    send_message(self.request, response)
                except (OSError, ConnectionError, ProtocolError):
                    return
        self.server = _ThreadingServer((self.config.host, self.config.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self.server.server_address

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def request(peer: tuple[str, int], command: str, *, timeout: float = 5.0, **fields) -> dict:
    with socket.create_connection(peer, timeout=timeout) as sock:
        sock.settimeout(timeout)
        send_message(sock, {"network": NETWORK_ID, "version": PROTOCOL_VERSION,
                            "cmd": command, **fields})
        response = recv_message(sock)
    if not response.get("ok"):
        raise ProtocolError(response.get("error", "peer rejected request"))
    return response


def sync_from_peer(coordinator: MiningCoordinator, peer: tuple[str, int], *, timeout: float = 5.0) -> int:
    """Download the peer's active chain and apply greater-work fork choice."""
    hello = request(peer, "hello", timeout=timeout)
    if hello.get("network") != NETWORK_ID or hello.get("version") != PROTOCOL_VERSION:
        raise ProtocolError("peer handshake mismatch")
    remote = []
    start = 0
    while start <= hello["height"]:
        result = request(peer, "get_blocks", timeout=timeout, start_height=start)
        items = result.get("blocks")
        if not isinstance(items, list) or not items:
            break
        for item in items:
            remote.append(Block.from_obj(item))
        next_height = result.get("next_height")
        if not isinstance(next_height, int) or next_height <= start:
            raise ProtocolError("invalid peer next_height")
        start = next_height
    if len(remote) != hello["height"] + 1:
        raise ProtocolError("peer returned an incomplete active chain")
    old_height = coordinator.chain.height
    coordinator.consider_chain(remote)
    return max(0, coordinator.chain.height - old_height)


def _make_locator(blocks) -> list[str]:
    """Build a bounded exponentially-spaced locator from an active chain."""
    if not blocks:
        return []
    hashes = [b.hash() for b in blocks]
    out = []
    pos = len(hashes) - 1
    step = 1
    while pos >= 0:
        out.append(hashes[pos])
        if len(out) > 10:
            step *= 2
        pos -= step
    if out[-1] != hashes[0]:
        out.append(hashes[0])
    return out[:128]


def _validate_header(header: dict, parent, ancestor_timestamps: list[int]) -> None:
    """Validate the testnet header fields before requesting its full block."""
    required = {"height", "prev_hash", "txids", "bits", "timestamp", "nonce"}
    if not isinstance(header, dict) or set(header) != required:
        raise ProtocolError("malformed block header")
    if not isinstance(header["height"], int) or header["height"] != parent.height + 1:
        raise ProtocolError("non-contiguous header height")
    if header["prev_hash"] != parent.hash():
        raise ProtocolError("header parent mismatch")
    if (not isinstance(header["txids"], list) or
            any(not isinstance(x, str) or len(x) != 64 for x in header["txids"])):
        raise ProtocolError("invalid header transaction identifiers")
    for key in ("timestamp", "bits", "nonce"):
        if not isinstance(header[key], int) or header[key] < 0:
            raise ProtocolError("invalid numeric header field")
    try:
        target = target_from_bits(header["bits"])
    except Exception as exc:
        raise ProtocolError("invalid compact target") from exc
    if target <= 0 or target > POW_LIMIT or bits_from_target(target) != header["bits"]:
        raise ProtocolError("non-canonical or out-of-range target")
    required_bits = expected_bits(header["height"], parent.bits, ancestor_timestamps)
    if header["bits"] != required_bits:
        raise ProtocolError("unexpected difficulty bits")
    if int(hash_hex(canon(header)), 16) > target:
        raise ProtocolError("header proof of work is insufficient")


def sync_headers_first(coordinator: MiningCoordinator, peer: tuple[str, int], *, timeout: float = 5.0) -> int:
    """Headers-first testnet sync: validate headers, then fetch matching blocks.

    The peer serves only its active chain. This is not a production headers
    protocol: it lacks authenticated peers, compact filters, side-branch
    serving, and a frozen consensus/header serialization specification.
    """
    hello = request(peer, "hello", timeout=timeout)
    if hello.get("network") != NETWORK_ID or hello.get("version") != PROTOCOL_VERSION:
        raise ProtocolError("peer handshake mismatch")
    local = list(coordinator.chain.blocks)
    locator = _make_locator(local)
    first = request(peer, "get_headers", timeout=timeout, locator=locator)
    common_hash = first.get("common_hash")
    common_height = next((i for i, b in enumerate(local) if b.hash() == common_hash), None)
    if common_height is None:
        raise ProtocolError("peer common block is not in local active chain")
    headers = list(first.get("headers", []))
    remote_height = first.get("tip_height")
    if not isinstance(remote_height, int) or remote_height < common_height:
        raise ProtocolError("invalid remote height")
    while headers and headers[-1]["height"] < remote_height:
        last_hash = hash_hex(canon(headers[-1]))
        page = request(peer, "get_headers", timeout=timeout, locator=[last_hash])
        next_headers = page.get("headers")
        if not isinstance(next_headers, list):
            raise ProtocolError("invalid headers response")
        if not next_headers:
            break
        headers.extend(next_headers)
        if len(headers) > 1_000_000:
            raise ProtocolError("header response exceeds synchronization limit")
    if headers and headers[-1]["height"] != remote_height:
        raise ProtocolError("peer returned incomplete header chain")

    parent = local[common_height]
    timestamps = [b.timestamp for b in local[:common_height + 1]]
    for header in headers:
        _validate_header(header, parent, timestamps)
        parent = type("HeaderParent", (), {
            "height": header["height"], "bits": header["bits"],
            "timestamp": header["timestamp"],
            "hash": lambda self, h=header: hash_hex(canon(h)),
        })()
        timestamps.append(header["timestamp"])

    downloaded = []
    hashes = [hash_hex(canon(h)) for h in headers]
    for offset in range(0, len(hashes), MAX_BLOCKS_PER_RESPONSE):
        batch = hashes[offset:offset + MAX_BLOCKS_PER_RESPONSE]
        result = request(peer, "get_blocks_by_hash", timeout=timeout, hashes=batch)
        objects = result.get("blocks")
        if not isinstance(objects, list) or len(objects) != len(batch):
            raise ProtocolError("peer returned incomplete block data")
        for expected_hash, obj, expected_header in zip(batch, objects, headers[offset:offset + len(batch)]):
            block = Block.from_obj(obj)
            if block.hash() != expected_hash or block.header_obj() != expected_header:
                raise ProtocolError("block does not match previously validated header")
            downloaded.append(block)

    candidate = local[:common_height + 1] + downloaded
    old_height = coordinator.chain.height
    coordinator.consider_chain(candidate)
    return max(0, coordinator.chain.height - old_height)
