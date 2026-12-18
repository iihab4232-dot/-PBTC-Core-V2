"""Experimental canonical binary transaction codec for PBTC protocol review.

This is a versioned engineering format. It is deliberately separate from the
legacy JSON transaction ID/signature path until a network-wide activation rule
and address/script format are frozen.
"""
from __future__ import annotations
import struct
from .crypto import hash_hex
from .consensus import MAX_MONEY


class TxCodecError(ValueError):
    pass


TX_VERSION = 1
MAX_INPUTS = 100_000
MAX_OUTPUTS = 100_000
MAX_FIELD = 10_000
MAX_TX_BYTES = 4_000_000


def compact_size(value: int) -> bytes:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xffffffffffffffff:
        raise TxCodecError('CompactSize value out of range')
    if value < 253:
        return bytes((value,))
    if value <= 0xffff:
        return b'\xfd' + struct.pack('<H', value)
    if value <= 0xffffffff:
        return b'\xfe' + struct.pack('<I', value)
    return b'\xff' + struct.pack('<Q', value)


def read_compact(data: bytes, pos: int) -> tuple[int, int]:
    if pos >= len(data):
        raise TxCodecError('truncated CompactSize')
    tag = data[pos]
    pos += 1
    if tag < 253:
        return tag, pos
    size = {253: 2, 254: 4, 255: 8}[tag]
    if pos + size > len(data):
        raise TxCodecError('truncated CompactSize payload')
    value = int.from_bytes(data[pos:pos + size], 'little')
    if (tag == 253 and value < 253) or (tag == 254 and value <= 0xffff) or (tag == 255 and value <= 0xffffffff):
        raise TxCodecError('non-canonical CompactSize')
    return value, pos + size


def _varbytes(raw: bytes) -> bytes:
    if not isinstance(raw, bytes) or len(raw) > MAX_FIELD:
        raise TxCodecError('byte field exceeds limit')
    return compact_size(len(raw)) + raw


def _read_varbytes(data: bytes, pos: int) -> tuple[bytes, int]:
    size, pos = read_compact(data, pos)
    if size > MAX_FIELD or pos + size > len(data):
        raise TxCodecError('invalid or truncated byte field')
    return data[pos:pos + size], pos + size


def serialize_transaction(tx) -> bytes:
    """Serialize a Transaction using the PBTC-TX2 draft wire format.

    Hashes are serialized in internal digest byte order (reverse of displayed
    txid). Address strings remain UTF-8 payloads for compatibility and are NOT
    a finalized locking-script standard.
    """
    if len(tx.inputs) > MAX_INPUTS or len(tx.outputs) > MAX_OUTPUTS:
        raise TxCodecError('too many transaction inputs or outputs')
    if not isinstance(tx.coinbase, bool):
        raise TxCodecError('coinbase flag must be boolean')
    flags = 1 if tx.coinbase else 0
    out = bytearray(struct.pack('<IB', TX_VERSION, flags))
    out.extend(compact_size(len(tx.inputs)))
    for item in tx.inputs:
        if not isinstance(item.txid, str) or len(item.txid) != 64:
            raise TxCodecError('input txid must be 32-byte hexadecimal')
        try:
            txid = bytes.fromhex(item.txid)
            pubkey = bytes.fromhex(item.pubkey) if item.pubkey else b''
            signature = bytes.fromhex(item.signature) if item.signature else b''
        except ValueError as exc:
            raise TxCodecError('input contains invalid hexadecimal data') from exc
        if len(txid) != 32 or not 0 <= item.vout <= 0xffffffff:
            raise TxCodecError('invalid input outpoint')
        out.extend(txid[::-1])
        out.extend(struct.pack('<I', item.vout))
        out.extend(_varbytes(pubkey))
        out.extend(_varbytes(signature))
    out.extend(compact_size(len(tx.outputs)))
    for item in tx.outputs:
        if not isinstance(item.value, int) or isinstance(item.value, bool) or not 0 <= item.value <= MAX_MONEY:
            raise TxCodecError('output value outside money range')
        if not isinstance(item.address, str):
            raise TxCodecError('output address must be text')
        try:
            address = item.address.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise TxCodecError('invalid output address encoding') from exc
        out.extend(struct.pack('<Q', item.value))
        out.extend(_varbytes(address))
    if not isinstance(tx.coinbase_data, str):
        raise TxCodecError('coinbase data must be text')
    try:
        coinbase_data = tx.coinbase_data.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise TxCodecError('invalid coinbase data encoding') from exc
    out.extend(_varbytes(coinbase_data))
    if len(out) > MAX_TX_BYTES:
        raise TxCodecError('transaction exceeds maximum size')
    if tx.coinbase and (tx.inputs or not tx.outputs):
        raise TxCodecError('coinbase must have no inputs and at least one output')
    if not tx.coinbase and (not tx.inputs or not tx.outputs):
        raise TxCodecError('ordinary transaction must have inputs and outputs')
    return bytes(out)


def deserialize_transaction(raw: bytes):
    from .transaction import Transaction, TxInput, TxOutput
    if not isinstance(raw, (bytes, bytearray)) or not 9 <= len(raw) <= MAX_TX_BYTES:
        raise TxCodecError('invalid transaction byte length')
    data = bytes(raw)
    version, flags = struct.unpack('<IB', data[:5])
    if version != TX_VERSION:
        raise TxCodecError('unsupported transaction version')
    if flags & ~1:
        raise TxCodecError('unknown transaction flag bits')
    coinbase = bool(flags & 1)
    pos = 5
    n_inputs, pos = read_compact(data, pos)
    if n_inputs > MAX_INPUTS:
        raise TxCodecError('too many transaction inputs')
    inputs = []
    for _ in range(n_inputs):
        if pos + 36 > len(data):
            raise TxCodecError('truncated transaction outpoint')
        txid = data[pos:pos + 32][::-1].hex(); pos += 32
        vout = struct.unpack('<I', data[pos:pos + 4])[0]; pos += 4
        pubkey, pos = _read_varbytes(data, pos)
        signature, pos = _read_varbytes(data, pos)
        inputs.append(TxInput(txid, vout, pubkey.hex(), signature.hex()))
    n_outputs, pos = read_compact(data, pos)
    if n_outputs > MAX_OUTPUTS:
        raise TxCodecError('too many transaction outputs')
    outputs = []
    for _ in range(n_outputs):
        if pos + 8 > len(data):
            raise TxCodecError('truncated transaction output value')
        value = struct.unpack('<Q', data[pos:pos + 8])[0]; pos += 8
        if value > MAX_MONEY:
            raise TxCodecError('output value outside money range')
        address_raw, pos = _read_varbytes(data, pos)
        try:
            address = address_raw.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise TxCodecError('invalid UTF-8 output address') from exc
        outputs.append(TxOutput(value, address))
    coinbase_raw, pos = _read_varbytes(data, pos)
    try:
        coinbase_data = coinbase_raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise TxCodecError('invalid UTF-8 coinbase data') from exc
    if pos != len(data):
        raise TxCodecError('trailing bytes after transaction')
    if coinbase and (inputs or not outputs):
        raise TxCodecError('invalid coinbase structure')
    if not coinbase and (not inputs or not outputs):
        raise TxCodecError('invalid ordinary transaction structure')
    tx = Transaction(inputs, outputs, coinbase, coinbase_data)
    # Round-trip equality rejects alternate/non-canonical representations.
    if serialize_transaction(tx) != data:
        raise TxCodecError('non-canonical transaction encoding')
    return tx


def transaction_id_v2(tx) -> str:
    return hash_hex(serialize_transaction(tx))
