"""Experimental PBTC versioned Base58Check P2PKH scripts.

The version byte is a draft value (0x35) and MUST NOT be used as a public
network address until the network parameters are frozen.
"""
from __future__ import annotations
import hashlib
from .crypto import sha256d

ADDRESS_VERSION = 0x35  # draft/test-only; reserve final mainnet version separately
ADDRESS_PAYLOAD_LEN = 21
ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
ALPHABET_INDEX = {c: i for i, c in enumerate(ALPHABET)}

class ScriptV2Error(ValueError):
    pass


def hash160(data: bytes) -> bytes:
    return hashlib.new('ripemd160', hashlib.sha256(data).digest()).digest()


def b58encode(raw: bytes) -> str:
    zeros = len(raw) - len(raw.lstrip(b'\x00'))
    n = int.from_bytes(raw, 'big')
    out = ''
    while n:
        n, rem = divmod(n, 58)
        out = ALPHABET[rem] + out
    return '1' * zeros + (out or ('' if zeros else '1'))


def b58decode(text: str) -> bytes:
    if not isinstance(text, str) or not text:
        raise ScriptV2Error('address must be non-empty text')
    n = 0
    for char in text:
        if char not in ALPHABET_INDEX:
            raise ScriptV2Error('invalid Base58 character')
        n = n * 58 + ALPHABET_INDEX[char]
    body = n.to_bytes((n.bit_length() + 7) // 8, 'big') if n else b''
    zeros = len(text) - len(text.lstrip('1'))
    return b'\x00' * zeros + body


def encode_p2pkh_address(pubkey: bytes, *, version: int = ADDRESS_VERSION) -> str:
    if not isinstance(pubkey, bytes) or not pubkey:
        raise ScriptV2Error('public key must be bytes')
    if not 0 <= version <= 255:
        raise ScriptV2Error('address version outside uint8 range')
    payload = bytes([version]) + hash160(pubkey)
    return b58encode(payload + sha256d(payload)[:4])


def decode_p2pkh_address(address: str, *, version: int = ADDRESS_VERSION) -> bytes:
    raw = b58decode(address)
    if len(raw) != ADDRESS_PAYLOAD_LEN + 4:
        raise ScriptV2Error('invalid address length')
    payload, checksum = raw[:-4], raw[-4:]
    if sha256d(payload)[:4] != checksum:
        raise ScriptV2Error('address checksum mismatch')
    if payload[0] != version:
        raise ScriptV2Error('wrong address network version')
    return payload[1:]


def p2pkh_script(pubkey_hash: bytes) -> bytes:
    if not isinstance(pubkey_hash, bytes) or len(pubkey_hash) != 20:
        raise ScriptV2Error('P2PKH hash must be 20 bytes')
    # OP_DUP OP_HASH160 PUSH20 <hash160> OP_EQUALVERIFY OP_CHECKSIG
    return b'\x76\xa9\x14' + pubkey_hash + b'\x88\xac'


def script_for_address(address: str, *, version: int = ADDRESS_VERSION) -> bytes:
    return p2pkh_script(decode_p2pkh_address(address, version=version))


def is_standard_p2pkh_script(script: bytes) -> bool:
    return isinstance(script, bytes) and len(script) == 25 and script[:3] == b'\x76\xa9\x14' and script[-2:] == b'\x88\xac'
