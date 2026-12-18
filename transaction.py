import json
from dataclasses import dataclass
from .crypto import sign, verify

def canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()

@dataclass
class TxInput:
    txid: str
    vout: int
    pubkey: str = ''
    signature: str = ''

@dataclass
class TxOutput:
    value: int
    address: str

@dataclass
class Transaction:
    inputs: list
    outputs: list
    coinbase: bool = False
    coinbase_data: str = ''
    def unsigned_obj(self):
        return {'inputs':[{'txid':i.txid,'vout':i.vout,'pubkey':i.pubkey} for i in self.inputs], 'outputs':[{'value':o.value,'address':o.address} for o in self.outputs], 'coinbase':self.coinbase}
    def signing_message(self, index: int) -> bytes:
        return canon({'tx':self.unsigned_obj(), 'input_index':index})
    def txid(self) -> str:
        from .crypto import hash_hex
        return hash_hex(canon(self.to_obj()))

    def serialize_v2(self) -> bytes:
        from .txcodec_v2 import serialize_transaction
        return serialize_transaction(self)

    def txid_v2(self) -> str:
        from .txcodec_v2 import transaction_id_v2
        return transaction_id_v2(self)
    def to_obj(self):
        obj = {'inputs':[i.__dict__ for i in self.inputs], 'outputs':[o.__dict__ for o in self.outputs], 'coinbase':self.coinbase}
        # Preserve historical encoding for ordinary transactions; coinbase data
        # makes otherwise-identical rewards unique across block heights.
        if self.coinbase_data:
            obj['coinbase_data'] = self.coinbase_data
        return obj
    @classmethod
    def from_obj(cls, x):
        return cls([TxInput(**i) for i in x['inputs']], [TxOutput(**o) for o in x['outputs']], x.get('coinbase',False), x.get('coinbase_data',''))
    def sign_input(self, index: int, key):
        from .crypto import public_key_bytes
        self.inputs[index].pubkey = public_key_bytes(key).hex()
        self.inputs[index].signature = sign(key, self.signing_message(index))
    def verify_input(self, index: int) -> bool:
        i=self.inputs[index]
        try: return verify(bytes.fromhex(i.pubkey), self.signing_message(index), i.signature)
        except ValueError: return False
