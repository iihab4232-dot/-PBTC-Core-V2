import json, os
from pathlib import Path
from .crypto import new_private_key, private_key_bytes, load_private_key, public_key_bytes, address_from_pubkey

def create_wallet(path: str):
    key = new_private_key()
    pub = public_key_bytes(key)
    obj = {'private_key_pem': private_key_bytes(key).decode(), 'public_key': pub.hex(), 'address': address_from_pubkey(pub)}
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f: json.dump(obj, f, indent=2)
    return obj

def load_wallet(path: str):
    obj = json.loads(Path(path).read_text())
    key = load_private_key(obj['private_key_pem'].encode())
    pub = public_key_bytes(key)
    if pub.hex() != obj['public_key'] or address_from_pubkey(pub) != obj['address']:
        raise ValueError('wallet file integrity check failed')
    return key, obj['address'], pub
