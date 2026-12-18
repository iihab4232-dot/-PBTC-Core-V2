import json, os, time
from pathlib import Path
from .block import Block, target_from_bits
from .transaction import Transaction, TxInput, TxOutput
from .consensus import GENESIS_BITS, subsidy, MAX_MONEY, expected_bits
from .crypto import address_from_pubkey

class Chain:
    def __init__(self, datadir):
        self.path=Path(datadir)/'chain.json'; self.path.parent.mkdir(parents=True,exist_ok=True)
        if self.path.exists(): self.blocks=[Block.from_obj(x) for x in json.loads(self.path.read_text())]
        else: self.blocks=[]; self._save()
        if not self.blocks: self._create_genesis()
    def _save(self):
        tmp=self.path.with_suffix('.tmp'); tmp.write_text(json.dumps([b.to_obj() for b in self.blocks],separators=(',',':'))); os.replace(tmp,self.path)
    def _create_genesis(self):
        b=Block(0,'0'*64,[],GENESIS_BITS,timestamp=1700000000); b.mine(); self.blocks=[b]; self._save()
    @property
    def height(self): return len(self.blocks)-1
    def utxos(self):
        u={}
        for b in self.blocks:
            for tx in b.transactions:
                if not tx.coinbase:
                    for i in tx.inputs: u.pop(f"{i.txid}:{i.vout}",None)
                tid=tx.txid()
                for n,o in enumerate(tx.outputs): u[f'{tid}:{n}']={'value':o.value,'address':o.address}
        return u
    def add_block(self, block):
        if block.height != self.height+1 or block.prev_hash != self.blocks[-1].hash(): raise ValueError('wrong height or previous hash')
        timestamps=[b.timestamp for b in self.blocks]
        want=expected_bits(block.height,self.blocks[-1].bits,timestamps)
        if block.bits != want: raise ValueError('unexpected difficulty bits')
        if int(block.hash(),16)>target_from_bits(block.bits): raise ValueError('insufficient proof of work')
        if not block.transactions or not block.transactions[0].coinbase: raise ValueError('first transaction must be coinbase')
        if any(t.coinbase for t in block.transactions[1:]): raise ValueError('multiple coinbase transactions')
        if block.transactions[0].coinbase_data != str(block.height): raise ValueError('coinbase height commitment mismatch')
        u=self.utxos(); fees=0
        for tx in block.transactions[1:]:
            if not tx.inputs or not tx.outputs: raise ValueError('empty transaction')
            total_in=0
            for n,i in enumerate(tx.inputs):
                key=f'{i.txid}:{i.vout}'
                if key not in u: raise ValueError('missing or already spent UTXO')
                prev=u[key]
                if address_from_pubkey(bytes.fromhex(i.pubkey)) != prev['address']: raise ValueError('input does not own UTXO')
                if not tx.verify_input(n): raise ValueError('invalid signature')
                total_in += prev['value']; del u[key]
            total_out=sum(o.value for o in tx.outputs)
            if any(o.value<0 for o in tx.outputs) or total_out>total_in: raise ValueError('invalid output values')
            fees += total_in-total_out
            tid=tx.txid()
            for n,o in enumerate(tx.outputs): u[f'{tid}:{n}']={'value':o.value,'address':o.address}
        reward=sum(o.value for o in block.transactions[0].outputs)
        if reward>subsidy(block.height)+fees: raise ValueError('coinbase reward exceeds subsidy and fees')
        self.blocks.append(block); self._save()
    def mine_block(self, address):
        h=self.height+1; prev=self.blocks[-1]
        bits=expected_bits(h,prev.bits,[b.timestamp for b in self.blocks])
        cb=Transaction([], [TxOutput(subsidy(h),address)], True, str(h))
        b=Block(h,prev.hash(),[cb],bits); b.mine(); self.add_block(b); return b
    def verify(self):
        # Rebuild sequentially to validate all blocks and UTXO transitions.
        if not self.blocks or self.blocks[0].height!=0: return False
        for n,b in enumerate(self.blocks[1:],1):
            if b.height!=n or b.prev_hash!=self.blocks[n-1].hash(): return False
            if int(b.hash(),16)>target_from_bits(b.bits): return False
        return True
    def info(self): return {'network':'PBTC-DEVNET','height':self.height,'blocks':len(self.blocks),'tip':self.blocks[-1].hash(),'utxo_count':len(self.utxos())}
