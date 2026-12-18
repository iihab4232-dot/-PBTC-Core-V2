import unittest
from pbtc.consensus_math import (
    block_proof, decode_compact, encode_compact, median_time_past, retarget_bits,
)

class ConsensusMathTests(unittest.TestCase):
    def test_compact_round_trip(self):
        for target in (0x7fffff, 0x123400, (1 << 224) - 1, (1 << 240) + 123456):
            encoded = encode_compact(target)
            decoded = decode_compact(encoded)
            self.assertLessEqual(decoded, target)
            self.assertEqual(encode_compact(decoded), encoded)

    def test_rejects_invalid_compact(self):
        for bits in (0, 0x1d80ffff, 0x23000001, 0x01000001):
            with self.assertRaises(ValueError):
                decode_compact(bits)

    def test_pow_limit(self):
        limit = decode_compact(0x207fffff)
        with self.assertRaises(ValueError):
            decode_compact(0x2100ffff, pow_limit=limit)

    def test_chainwork_harder_target_has_more_work(self):
        easy = block_proof(0x207fffff)
        harder = block_proof(0x1f7fffff)
        self.assertGreater(harder, easy)

    def test_median_time_past(self):
        self.assertEqual(median_time_past([9, 1, 7, 3, 5]), 5)
        self.assertEqual(median_time_past(list(range(20)), 11), 14)

    def test_retarget_clamps_fast_and_slow_periods(self):
        limit = decode_compact(0x207fffff)
        fast = retarget_bits(0x207fffff, 1000, 1000, interval=10, target_spacing=600, pow_limit=limit)
        slow = retarget_bits(0x207fffff, 1000, 100000, interval=10, target_spacing=600, pow_limit=limit)
        self.assertLessEqual(decode_compact(fast), limit // 4)
        self.assertGreater(decode_compact(fast), (limit // 4) - (1 << 232))
        self.assertEqual(decode_compact(slow), limit)

if __name__ == '__main__':
    unittest.main()
