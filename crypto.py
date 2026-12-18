import hashlib
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.exceptions import InvalidSignature

CURVE = ec.SECP256K1()

def sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()

def hash_hex(data: bytes) -> str:
    return sha256d(data)[::-1].hex()

def new_private_key():
    return ec.generate_private_key(CURVE)

def private_key_bytes(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())

def load_private_key(data: bytes):
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key.curve, ec.SECP256K1):
        raise ValueError('wallet key must use secp256k1')
    return key

def public_key_bytes(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

def address_from_pubkey(pub: bytes) -> str:
    # Experimental readable address; replace with a versioned checksummed format before mainnet.
    return 'pbtc1' + hashlib.new('ripemd160', hashlib.sha256(pub).digest()).hexdigest()

def sign(key, message: bytes) -> str:
    return key.sign(message, ec.ECDSA(hashes.SHA256())).hex()

def verify(pub: bytes, message: bytes, signature_hex: str) -> bool:
    try:
        key = serialization.load_der_public_key(pub)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256K1):
            return False
        key.verify(bytes.fromhex(signature_hex), message, ec.ECDSA(hashes.SHA256()))
        return True
    except (ValueError, InvalidSignature, TypeError):
        return False
