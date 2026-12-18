import tempfile
import unittest
from pathlib import Path

from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.consensus_v2 import BlockHeaderV2, BlockV2, block_merkle_root
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import encode_p2pkh_address
from pbtc.transaction import Transaction, TxOutput
from pbtc.v2_state_db import V2StateDB, V2StateError, ZERO_HASH


class V2StateDBTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'state.sqlite'
        key = new_private_key()
        self.address = encode_p2pkh_address(public_key_bytes(key))

    def tearDown(self):
        self.tmp.cleanup()

    def make_block(self, height=1, prev=ZERO_HASH, amount=None, timestamp=1000, bad_root=False):
        reward = subsidy(height) if amount is None else amount
        coinbase = Transaction([], [TxOutput(reward, self.address)], True, str(height))
        root = block_merkle_root([coinbase.txid_v2()])
        if bad_root:
            root = '11' * 32
        header = BlockHeaderV2(2, prev, root, timestamp, GENESIS_BITS, 0)
        block = BlockV2(header, [coinbase])
        for nonce in range(1000):
            header = BlockHeaderV2(2, prev, root, timestamp, GENESIS_BITS, nonce)
            block = BlockV2(header, [coinbase])
            try:
                if header.check_pow():
                    return block
            except Exception:
                pass
        self.fail('could not mine easy test block')

    def test_connect_and_reopen_persists_tip_and_utxo(self):
        db = V2StateDB(self.path)
        block = self.make_block()
        result = db.connect_block(block, height=1, expected_bits=GENESIS_BITS,
                                  median_time_past=0, now=1000)
        self.assertEqual(result['height'], 1)
        self.assertEqual(result['utxo_count'], 1)
        reopened = V2StateDB(self.path)
        self.assertEqual(reopened.tip()['hash'], block.header.hash())
        self.assertEqual(len(reopened.utxo_snapshot()), 1)
        self.assertTrue(reopened.audit()['ok'])
        self.assertEqual(reopened.get_block(1), block.serialize())

    def test_wrong_parent_is_rejected_without_state_change(self):
        db = V2StateDB(self.path)
        block = self.make_block(prev='22' * 32)
        with self.assertRaises(V2StateError):
            db.connect_block(block, height=1, expected_bits=GENESIS_BITS,
                             median_time_past=0, now=1000)
        self.assertEqual(db.tip()['height'], 0)
        self.assertEqual(db.utxo_snapshot(), {})

    def test_bad_merkle_commitment_is_rejected(self):
        db = V2StateDB(self.path)
        block = self.make_block(bad_root=True)
        with self.assertRaises(V2StateError):
            db.connect_block(block, height=1, expected_bits=GENESIS_BITS,
                             median_time_past=0, now=1000)
        self.assertEqual(db.tip()['height'], 0)

    def test_coinbase_overpayment_rolls_back_entire_transition(self):
        db = V2StateDB(self.path)
        block = self.make_block(amount=subsidy(1) + 1)
        with self.assertRaises(ValueError):
            db.connect_block(block, height=1, expected_bits=GENESIS_BITS,
                             median_time_past=0, now=1000)
        self.assertEqual(db.tip()['height'], 0)
        self.assertEqual(db.utxo_snapshot(), {})
        self.assertTrue(db.audit()['ok'])

    def test_rejects_wrong_bits_and_mtp(self):
        db = V2StateDB(self.path)
        block = self.make_block()
        with self.assertRaises(V2StateError):
            db.connect_block(block, height=1, expected_bits=GENESIS_BITS - 1,
                             median_time_past=0, now=1000)
        with self.assertRaises(V2StateError):
            db.connect_block(block, height=1, expected_bits=GENESIS_BITS,
                             median_time_past=1000, now=1000)
        self.assertEqual(db.tip()['height'], 0)


if __name__ == '__main__':
    unittest.main()
