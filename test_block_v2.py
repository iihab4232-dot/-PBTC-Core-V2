import unittest
from pbtc.consensus_v2 import BlockHeaderV2, BlockV2, ConsensusV2Error, block_merkle_root
from pbtc.consensus import GENESIS_BITS
from pbtc.transaction import Transaction, TxOutput

class BlockV2Tests(unittest.TestCase):
    def make_block(self):
        tx = Transaction([], [TxOutput(50 * 100_000_000, 'pbtc1' + '1' * 40)], True, '1')
        root = block_merkle_root([tx.txid_v2()])
        header = BlockHeaderV2(2, '00' * 32, root, 1700000001, GENESIS_BITS, 0)
        return BlockV2(header, [tx])

    def test_round_trip_and_commitment(self):
        block = self.make_block()
        raw = block.serialize()
        decoded = BlockV2.deserialize(raw)
        self.assertEqual(decoded.header, block.header)
        self.assertEqual([x.txid_v2() for x in decoded.transactions], [x.txid_v2() for x in block.transactions])
        self.assertTrue(decoded.validate_commitment())

    def test_wrong_merkle_root_rejected(self):
        block = self.make_block()
        block.header = BlockHeaderV2(2, '00' * 32, '11' * 32, 1700000001, GENESIS_BITS, 0)
        with self.assertRaises(ConsensusV2Error):
            block.serialize()

    def test_trailing_bytes_rejected(self):
        with self.assertRaises(ConsensusV2Error):
            BlockV2.deserialize(self.make_block().serialize() + b'junk')

    def test_truncated_block_rejected(self):
        with self.assertRaises(ConsensusV2Error):
            BlockV2.deserialize(b'\x00' * 20)

    def test_noncanonical_compact_size_rejected(self):
        block = self.make_block()
        raw = block.header.serialize() + b'\xfd\x01\x00'
        with self.assertRaises(ConsensusV2Error):
            BlockV2.deserialize(raw)

if __name__ == '__main__':
    unittest.main()
