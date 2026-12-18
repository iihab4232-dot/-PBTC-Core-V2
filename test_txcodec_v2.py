import unittest
from pbtc.crypto import new_private_key, address_from_pubkey, public_key_bytes
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.txcodec_v2 import serialize_transaction, deserialize_transaction, TxCodecError, compact_size


class TransactionCodecV2Tests(unittest.TestCase):
    def test_coinbase_round_trip_and_distinct_v2_txid(self):
        tx = Transaction([], [TxOutput(5_000_000_000, 'pbtc1' + 'a' * 40)], True, 'height:1')
        raw = serialize_transaction(tx)
        decoded = deserialize_transaction(raw)
        self.assertEqual(serialize_transaction(decoded), raw)
        self.assertEqual(tx.txid_v2(), decoded.txid_v2())
        self.assertNotEqual(tx.txid(), tx.txid_v2())

    def test_signed_transaction_round_trip(self):
        key = new_private_key()
        pub = public_key_bytes(key)
        tx = Transaction([TxInput('12' * 32, 3)], [TxOutput(123456, address_from_pubkey(pub))])
        tx.sign_input(0, key)
        decoded = deserialize_transaction(serialize_transaction(tx))
        self.assertEqual(tx.txid_v2(), decoded.txid_v2())
        self.assertEqual(tx.inputs[0].pubkey, decoded.inputs[0].pubkey)
        self.assertEqual(tx.inputs[0].signature, decoded.inputs[0].signature)

    def test_reject_noncanonical_compact_size(self):
        with self.assertRaises(TxCodecError):
            from pbtc.txcodec_v2 import read_compact
            read_compact(b'\xfd\xfc\x00', 0)

    def test_reject_trailing_bytes(self):
        tx = Transaction([], [TxOutput(1, 'pbtc1' + 'b' * 40)], True, '1')
        with self.assertRaises(TxCodecError):
            deserialize_transaction(serialize_transaction(tx) + b'\x00')

    def test_reject_unknown_flags(self):
        tx = Transaction([], [TxOutput(1, 'pbtc1' + 'c' * 40)], True, '1')
        raw = bytearray(serialize_transaction(tx)); raw[4] = 0x80
        with self.assertRaises(TxCodecError):
            deserialize_transaction(raw)

    def test_reject_money_overflow(self):
        tx = Transaction([], [TxOutput(1, 'pbtc1' + 'd' * 40)], True, '1')
        raw = bytearray(serialize_transaction(tx))
        # version(4), flags(1), input count(1), output count(1), then value(8)
        raw[7:15] = (2**63).to_bytes(8, 'little')
        with self.assertRaises(TxCodecError):
            deserialize_transaction(raw)

    def test_compact_size_boundaries(self):
        self.assertEqual(compact_size(252), b'\xfc')
        self.assertEqual(compact_size(253), b'\xfd\xfd\x00')
        self.assertEqual(compact_size(65536), b'\xfe\x00\x00\x01\x00')


if __name__ == '__main__':
    unittest.main()
