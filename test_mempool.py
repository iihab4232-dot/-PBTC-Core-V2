import tempfile
import unittest
from pbtc.block import Block
from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.crypto import new_private_key, public_key_bytes, address_from_pubkey
from pbtc.mempool import Mempool, MempoolError
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.utxo_state import UTXOState


class MempoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = UTXOState(self.tmp.name + '/utxo.sqlite')
        self.key = new_private_key()
        self.address = address_from_pubkey(public_key_bytes(self.key))
        cb = Transaction([], [TxOutput(subsidy(1), self.address)], True, "1")
        block = Block(1, '1' * 64, [cb], GENESIS_BITS, timestamp=1700000600)
        block.mine()
        self.state.connect_block(block, coinbase_maturity=0)
        self.mempool = Mempool(self.state, min_fee_rate=0, coinbase_maturity=0)
        self.cb = cb

    def tearDown(self):
        self.state.close()
        self.tmp.cleanup()

    def make_spend(self, fee=100):
        tx = Transaction([TxInput(self.cb.txid(), 0)],
                         [TxOutput(subsidy(1) - fee, 'pbtc1' + 'a' * 40)])
        tx.sign_input(0, self.key)
        return tx

    def test_add_and_remove(self):
        tx = self.make_spend()
        entry = self.mempool.add(tx, current_height=1)
        self.assertEqual(entry.fee, 100)
        self.assertEqual(self.mempool.snapshot()['transactions'], 1)
        self.assertTrue(self.mempool.remove(entry.txid))
        self.assertEqual(self.mempool.snapshot()['bytes'], 0)

    def test_conflicting_spend_rejected(self):
        self.mempool.add(self.make_spend(), current_height=1)
        with self.assertRaises(MempoolError):
            self.mempool.add(self.make_spend(fee=200), current_height=1)

    def test_invalid_signature_rejected(self):
        tx = self.make_spend()
        tx.inputs[0].signature = '00'
        with self.assertRaises(MempoolError):
            self.mempool.add(tx, current_height=1)

    def test_coinbase_maturity_enforced(self):
        pool = Mempool(self.state, min_fee_rate=0, coinbase_maturity=100)
        with self.assertRaises(MempoolError):
            pool.add(self.make_spend(), current_height=1)

    def test_capacity_enforced(self):
        pool = Mempool(self.state, min_fee_rate=0, max_bytes=1, coinbase_maturity=0)
        with self.assertRaises(MempoolError):
            pool.add(self.make_spend(), current_height=1)


if __name__ == '__main__':
    unittest.main()
