import tempfile, unittest
from pbtc.crypto import new_private_key, public_key_bytes, address_from_pubkey
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.chain import Chain
from pbtc.block import target_from_bits, bits_from_target
from pbtc.consensus import GENESIS_BITS, subsidy, COIN

class CoreTests(unittest.TestCase):
    def test_pow_compact_roundtrip(self):
        t=target_from_bits(GENESIS_BITS); self.assertEqual(bits_from_target(t),GENESIS_BITS)
    def test_subsidy(self):
        self.assertEqual(subsidy(1),50*COIN); self.assertEqual(subsidy(210000),25*COIN)
    def test_signature(self):
        k=new_private_key(); pub=public_key_bytes(k); addr=address_from_pubkey(pub)
        tx=Transaction([TxInput('a'*64,0)],[TxOutput(1,addr)])
        tx.sign_input(0,k); self.assertTrue(tx.verify_input(0))
    def test_chain_mining(self):
        with tempfile.TemporaryDirectory() as d:
            c=Chain(d); c.mine_block('pbtc1'+'1'*40)
            self.assertEqual(c.height,1); self.assertTrue(c.verify()); self.assertEqual(len(c.utxos()),1)

if __name__=='__main__': unittest.main()
