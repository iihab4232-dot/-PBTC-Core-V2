import unittest
from pbtc.consensus_v2 import (BlockHeaderV2, ConsensusV2Error,
                               block_merkle_root, merkle_root)
from pbtc.consensus import GENESIS_BITS

H1 = '01' * 32
H2 = '02' * 32
H3 = '03' * 32


class ConsensusV2Tests(unittest.TestCase):
    def test_header_round_trip_is_exactly_80_bytes(self):
        h = BlockHeaderV2(1, H1, H2, 1700000000, GENESIS_BITS, 7)
        raw = h.serialize()
        self.assertEqual(len(raw), 80)
        self.assertEqual(BlockHeaderV2.deserialize(raw), h)
        self.assertEqual(BlockHeaderV2.deserialize(raw).serialize(), raw)

    def test_header_rejects_wrong_size(self):
        with self.assertRaises(ConsensusV2Error):
            BlockHeaderV2.deserialize(b'bad')

    def test_header_rejects_bad_hash(self):
        with self.assertRaises(ConsensusV2Error):
            BlockHeaderV2(1, 'xyz', H2, 1, GENESIS_BITS, 0).serialize()

    def test_merkle_root_is_deterministic(self):
        root1, mutated1 = merkle_root([H1, H2, H3])
        root2, mutated2 = merkle_root([H1, H2, H3])
        self.assertEqual(root1, root2)
        self.assertFalse(mutated1)
        self.assertFalse(mutated2)
        self.assertEqual(len(root1), 64)

    def test_odd_leaf_is_duplicated_without_mutation(self):
        _, mutated = merkle_root([H1, H2, H3])
        self.assertFalse(mutated)

    def test_duplicate_adjacent_txids_are_mutated(self):
        _, mutated = merkle_root([H1, H1])
        self.assertTrue(mutated)
        with self.assertRaises(ConsensusV2Error):
            block_merkle_root([H1, H1])

    def test_empty_merkle_tree_rejected(self):
        with self.assertRaises(ConsensusV2Error):
            merkle_root([])

    def test_compact_header_pow_validation(self):
        # The regtest target is intentionally easy; mine this header locally.
        header = BlockHeaderV2(1, H1, H2, 1700000000, GENESIS_BITS, 0)
        for nonce in range(10000):
            candidate = BlockHeaderV2(1, H1, H2, 1700000000, GENESIS_BITS, nonce)
            if candidate.check_pow():
                self.assertTrue(candidate.check_pow())
                return
        self.fail('could not find a test nonce')


if __name__ == '__main__':
    unittest.main()
