import json, time
from .crypto import hash_hex

def canon(obj): return json.dumps(obj, sort_keys=True, separators=(',',':')).encode()

def target_from_bits(bits: int) -> int:
    exponent = bits >> 24; mantissa = bits & 0x007fffff
    if bits & 0x00800000 or mantissa == 0: raise ValueError('invalid compact target')
    return mantissa << (8 * (exponent - 3)) if exponent >= 3 else mantissa >> (8 * (3 - exponent))

def bits_from_target(target: int) -> int:
    size=(target.bit_length()+7)//8
    compact=target >> (8*(size-3)) if size>3 else target << (8*(3-size))
    if compact & 0x00800000: compact >>= 8; size += 1
    return (size << 24) | (compact & 0x007fffff)

class Block:
    def __init__(self, height, prev_hash, transactions, bits, timestamp=None, nonce=0):
        self.height=height; self.prev_hash=prev_hash; self.transactions=transactions; self.bits=bits
        self.timestamp=int(timestamp or time.time()); self.nonce=nonce
    def header_obj(self):
        return {'height':self.height,'prev_hash':self.prev_hash,'txids':[t.txid() for t in self.transactions], 'bits':self.bits,'timestamp':self.timestamp,'nonce':self.nonce}
    def hash(self): return hash_hex(canon(self.header_obj()))
    def to_obj(self): return {'header':self.header_obj(),'transactions':[t.to_obj() for t in self.transactions]}
    @classmethod
    def from_obj(cls, x):
        from .transaction import Transaction
        h=x['header']; return cls(h['height'],h['prev_hash'],[Transaction.from_obj(t) for t in x['transactions']],h['bits'],h['timestamp'],h['nonce'])
    def mine(self, max_tries=5_000_000):
        target=target_from_bits(self.bits)
        for _ in range(max_tries):
            if int(self.hash(),16) <= target: return self.hash()
            self.nonce += 1
        raise RuntimeError('nonce search limit reached; increase max_tries')
