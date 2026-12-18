import tempfile, unittest
from pbtc.utxo_state import UTXOState, UTXOError
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.block import Block
from pbtc.crypto import new_private_key, public_key_bytes, address_from_pubkey
from pbtc.consensus import GENESIS_BITS, subsidy

class UTXOStateTests(unittest.TestCase):
    def test_connect_and_disconnect_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            state=UTXOState(d+'/utxo.sqlite')
            key=new_private_key(); address=address_from_pubkey(public_key_bytes(key))
            cb=Transaction([], [TxOutput(subsidy(1),address)], True, "1")
            block=Block(1,'1'*64,[cb],GENESIS_BITS,timestamp=1700000600); block.mine()
            state.connect_block(block)
            self.assertEqual(len(state.all()),1)
            state.disconnect_tip(block.hash())
            self.assertEqual(len(state.all()),0)
            state.close()

    def test_signed_spend_and_double_spend_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            state=UTXOState(d+'/utxo.sqlite')
            key=new_private_key(); pub=public_key_bytes(key); address=address_from_pubkey(pub)
            receiver_key=new_private_key(); receiver=address_from_pubkey(public_key_bytes(receiver_key))
            cb1=Transaction([], [TxOutput(subsidy(1),address)], True, "1")
            b1=Block(1,'1'*64,[cb1],GENESIS_BITS,timestamp=1700000600); b1.mine(); state.connect_block(b1)
            spend=Transaction([TxInput(cb1.txid(),0)],[TxOutput(subsidy(1)-100,receiver)])
            spend.sign_input(0,key)
            cb2=Transaction([], [TxOutput(subsidy(2)+100,address)], True, "2")
            b2=Block(2,b1.hash(),[cb2,spend],GENESIS_BITS,timestamp=1700001200); b2.mine()
            state.connect_block(b2,coinbase_maturity=0)
            self.assertIsNotNone(state.get(spend.txid(),0))
            bad=Transaction([TxInput(cb1.txid(),0)],[TxOutput(1,receiver)])
            bad.sign_input(0,key)
            cb3=Transaction([], [TxOutput(subsidy(3),address)], True, "3")
            b3=Block(3,b2.hash(),[cb3,bad],GENESIS_BITS,timestamp=1700001800); b3.mine()
            with self.assertRaises(UTXOError): state.connect_block(b3,coinbase_maturity=0)
            self.assertIsNotNone(state.get(spend.txid(),0))
            state.close()

    def test_rejects_coinbase_overpayment_without_partial_state(self):
        with tempfile.TemporaryDirectory() as d:
            state=UTXOState(d+'/utxo.sqlite')
            cb=Transaction([], [TxOutput(subsidy(1)+1,'pbtc1'+'1'*40)], True, '1')
            block=Block(1,'1'*64,[cb],GENESIS_BITS,timestamp=1700000600); block.mine()
            with self.assertRaises(UTXOError): state.connect_block(block)
            self.assertEqual(state.all(),{})
            state.close()

if __name__=='__main__': unittest.main()
