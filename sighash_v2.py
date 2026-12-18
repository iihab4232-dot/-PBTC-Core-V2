"""Experimental, input-specific PBTC V2 signature hashing for P2PKH.

This is a review implementation, not an activated consensus rule. It commits
all transaction outpoints and outputs plus the current input's amount/script.
"""
from __future__ import annotations
import struct
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from .crypto import sha256d
from .script_v2 import script_for_address, hash160, is_standard_p2pkh_script

SIGHASH_ALL = 1
SECP256K1_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
DOMAIN = b'PBTC/SIGHASH/ALL/V2\x00'

class SigHashV2Error(ValueError):
    pass


def _varbytes(value: bytes) -> bytes:
    from .txcodec_v2 import compact_size
    return compact_size(len(value)) + value


def signature_preimage(tx, input_index: int, prevout_value: int, prevout_script: bytes) -> bytes:
    from .txcodec_v2 import compact_size
    if not 0 <= input_index < len(tx.inputs):
        raise SigHashV2Error('input index out of range')
    if not isinstance(prevout_value, int) or isinstance(prevout_value, bool) or not 0 <= prevout_value <= 21_000_000 * 100_000_000:
        raise SigHashV2Error('previous output value outside money range')
    if not is_standard_p2pkh_script(prevout_script):
        raise SigHashV2Error('unsupported previous output script')
    out = bytearray(DOMAIN)
    out.extend(struct.pack('<I', 1))  # transaction format version
    out.extend(struct.pack('<I', input_index))
    out.extend(compact_size(len(tx.inputs)))
    for item in tx.inputs:
        try:
            txid = bytes.fromhex(item.txid)
        except (TypeError, ValueError) as exc:
            raise SigHashV2Error('invalid input txid') from exc
        if len(txid) != 32 or not 0 <= item.vout <= 0xffffffff:
            raise SigHashV2Error('invalid input outpoint')
        out.extend(txid[::-1])
        out.extend(struct.pack('<I', item.vout))
    out.extend(compact_size(len(tx.outputs)))
    for item in tx.outputs:
        if not isinstance(item.value, int) or isinstance(item.value, bool) or not 0 <= item.value <= 21_000_000 * 100_000_000:
            raise SigHashV2Error('output value outside money range')
        try:
            script = script_for_address(item.address)
        except Exception as exc:
            raise SigHashV2Error('invalid output address') from exc
        out.extend(struct.pack('<Q', item.value))
        out.extend(_varbytes(script))
    out.extend(struct.pack('<Q', prevout_value))
    out.extend(_varbytes(prevout_script))
    out.extend(struct.pack('<I', SIGHASH_ALL))
    return bytes(out)


def signature_digest(tx, input_index: int, prevout_value: int, prevout_script: bytes) -> bytes:
    return sha256d(signature_preimage(tx, input_index, prevout_value, prevout_script))


def sign_input_v2(tx, input_index: int, private_key, prevout_value: int, prevout_script: bytes) -> str:
    from .crypto import public_key_bytes
    tx.inputs[input_index].pubkey = public_key_bytes(private_key).hex()
    digest = signature_digest(tx, input_index, prevout_value, prevout_script)
    der = private_key.sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
    r, s = decode_dss_signature(der)
    if s > SECP256K1_ORDER // 2:
        s = SECP256K1_ORDER - s
    signature = encode_dss_signature(r, s).hex()
    tx.inputs[input_index].signature = signature
    return signature


def verify_input_v2(tx, input_index: int, prevout_value: int, prevout_script: bytes) -> bool:
    try:
        item = tx.inputs[input_index]
        pub = bytes.fromhex(item.pubkey)
        der = bytes.fromhex(item.signature)
        key = load_der_public_key(pub)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256K1):
            return False
        r, s = decode_dss_signature(der)
        if s > SECP256K1_ORDER // 2:
            return False
        if not is_standard_p2pkh_script(prevout_script) or prevout_script[3:23] != hash160(pub):
            return False
        digest = signature_digest(tx, input_index, prevout_value, prevout_script)
        key.verify(der, digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        return True
    except (IndexError, ValueError, TypeError, InvalidSignature, SigHashV2Error):
        return False
