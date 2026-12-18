"""Version-2 consensus primitives for PBTC protocol review.

IMPORTANT: These primitives are deliberately not wired into Block.hash().
Enabling this header format changes every block hash and requires a new,
explicitly versioned network/genesis. Do not mix it with existing Devnet data.
"""
from __future__ import annotations
from dataclasses import dataclass
import struct

from .crypto import hash_hex, sha256d
from .block import target_from_bits, bits_from_target
from .consensus import POW_LIMIT


class ConsensusV2Error(ValueError):
    pass


def _display_hash_to_wire(value: str, field: str) -> bytes:
    if not isinstance(value, str) or len(value) != 64:
        raise ConsensusV2Error(f'{field} must be a 32-byte hexadecimal hash')
    try:
        raw = bytes.fromhex(value)
    except ValueError as exc:
        raise ConsensusV2Error(f'{field} is not hexadecimal') from exc
    if len(raw) != 32:
        raise ConsensusV2Error(f'{field} must be 32 bytes')
    # PBTC display hashes are reversed SHA256d digests; wire format stores
    # the corresponding internal digest byte order.
    return raw[::-1]


def _wire_hash_to_display(value: bytes) -> str:
    return value[::-1].hex()


def merkle_root(txids: list[str]) -> tuple[str, bool]:
    """Return (display-order Merkle root, mutation flag) for transaction IDs."""
    if not isinstance(txids, list) or not txids:
        raise ConsensusV2Error('a block must contain at least one transaction id')
    level = [_display_hash_to_wire(x, 'txid') for x in txids]
    mutated = False
    while len(level) > 1:
        next_level = []
        for i in range(0, len(level), 2):
            left = level[i]
            if i + 1 < len(level):
                right = level[i + 1]
                # Only a real adjacent pair is a mutation; odd-leaf padding is not.
                if left == right:
                    mutated = True
            else:
                right = left
            next_level.append(sha256d(left + right))
        level = next_level
    return _wire_hash_to_display(level[0]), mutated


@dataclass(frozen=True)
class BlockHeaderV2:
    """Fixed 80-byte header; all integers little-endian, hashes in wire order."""
    version: int
    prev_hash: str
    merkle_root: str
    timestamp: int
    bits: int
    nonce: int

    SIZE = 80

    def serialize(self) -> bytes:
        for name, value in (('version', self.version), ('timestamp', self.timestamp),
                            ('bits', self.bits), ('nonce', self.nonce)):
            if not isinstance(value, int) or not 0 <= value <= 0xffffffff:
                raise ConsensusV2Error(f'{name} outside uint32 range')
        prev = _display_hash_to_wire(self.prev_hash, 'prev_hash')
        root = _display_hash_to_wire(self.merkle_root, 'merkle_root')
        return (struct.pack('<I', self.version) + prev + root +
                struct.pack('<III', self.timestamp, self.bits, self.nonce))

    @classmethod
    def deserialize(cls, raw: bytes) -> 'BlockHeaderV2':
        if not isinstance(raw, (bytes, bytearray)) or len(raw) != cls.SIZE:
            raise ConsensusV2Error('header must be exactly 80 bytes')
        version = struct.unpack('<I', raw[:4])[0]
        prev = _wire_hash_to_display(bytes(raw[4:36]))
        root = _wire_hash_to_display(bytes(raw[36:68]))
        timestamp, bits, nonce = struct.unpack('<III', raw[68:80])
        return cls(version, prev, root, timestamp, bits, nonce)

    def hash(self) -> str:
        return hash_hex(self.serialize())

    def check_pow(self, *, pow_limit: int = POW_LIMIT) -> bool:
        try:
            target = target_from_bits(self.bits)
        except Exception as exc:
            raise ConsensusV2Error('invalid compact target') from exc
        if target <= 0 or target > pow_limit or bits_from_target(target) != self.bits:
            raise ConsensusV2Error('non-canonical or out-of-range target')
        return int(self.hash(), 16) <= target


def block_merkle_root(txids: list[str]) -> str:
    root, mutated = merkle_root(txids)
    if mutated:
        raise ConsensusV2Error('mutated Merkle tree: duplicate adjacent transaction ids')
    return root


def _compact_size(value: int) -> bytes:
    """Bitcoin-style CompactSize integer encoding for bounded vector lengths."""
    if not isinstance(value, int) or value < 0 or value > 0xffffffffffffffff:
        raise ConsensusV2Error('CompactSize value out of range')
    if value < 253:
        return bytes([value])
    if value <= 0xffff:
        return b'\xfd' + struct.pack('<H', value)
    if value <= 0xffffffff:
        return b'\xfe' + struct.pack('<I', value)
    return b'\xff' + struct.pack('<Q', value)


@dataclass
class BlockV2:
    """Experimental V2 block envelope binding canonical tx objects to an 80-byte header.

    Transaction bodies use the experimental PBTC-TX2 binary codec, prefixed by
    CompactSize lengths. Address strings are still legacy payloads, so this is not
    a finalized mainnet wire protocol.
    """
    header: BlockHeaderV2
    transactions: list

    def txids(self) -> list[str]:
        if not self.transactions:
            raise ConsensusV2Error('block must contain at least one transaction')
        try:
            return [tx.txid_v2() for tx in self.transactions]
        except Exception as exc:
            raise ConsensusV2Error('invalid transaction object in block') from exc

    def validate_commitment(self) -> bool:
        expected = block_merkle_root(self.txids())
        if expected != self.header.merkle_root:
            raise ConsensusV2Error('header Merkle root does not match transactions')
        return True

    def serialize(self) -> bytes:
        from .txcodec_v2 import serialize_transaction
        self.validate_commitment()
        out = bytearray(self.header.serialize())
        out.extend(_compact_size(len(self.transactions)))
        for tx in self.transactions:
            try:
                raw = serialize_transaction(tx)
            except Exception as exc:
                raise ConsensusV2Error('transaction cannot be encoded using PBTC-TX2') from exc
            out.extend(_compact_size(len(raw)))
            out.extend(raw)
        return bytes(out)

    @classmethod
    def deserialize(cls, raw: bytes) -> 'BlockV2':
        from .txcodec_v2 import deserialize_transaction
        if not isinstance(raw, (bytes, bytearray)) or len(raw) < BlockHeaderV2.SIZE + 1:
            raise ConsensusV2Error('truncated V2 block')
        data = bytes(raw)
        header = BlockHeaderV2.deserialize(data[:BlockHeaderV2.SIZE])
        pos = BlockHeaderV2.SIZE

        def read_compact():
            nonlocal pos
            if pos >= len(data):
                raise ConsensusV2Error('truncated CompactSize')
            tag = data[pos]; pos += 1
            if tag < 253:
                return tag
            sizes = {253: 2, 254: 4, 255: 8}
            size = sizes[tag]
            if pos + size > len(data):
                raise ConsensusV2Error('truncated CompactSize payload')
            value = int.from_bytes(data[pos:pos+size], 'little'); pos += size
            if (tag == 253 and value < 253) or (tag == 254 and value <= 0xffff) or (tag == 255 and value <= 0xffffffff):
                raise ConsensusV2Error('non-canonical CompactSize')
            return value

        count = read_compact()
        if count == 0 or count > 100_000:
            raise ConsensusV2Error('invalid transaction count')
        txs = []
        for _ in range(count):
            size = read_compact()
            if size > 4_000_000 or pos + size > len(data):
                raise ConsensusV2Error('invalid or truncated transaction payload')
            payload = data[pos:pos+size]; pos += size
            try:
                txs.append(deserialize_transaction(payload))
            except Exception as exc:
                raise ConsensusV2Error('malformed PBTC-TX2 transaction payload') from exc
        if pos != len(data):
            raise ConsensusV2Error('trailing bytes after V2 block')
        block = cls(header, txs)
        block.validate_commitment()
        return block
