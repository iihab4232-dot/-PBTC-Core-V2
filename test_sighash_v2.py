import unittest
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from pbtc.sighash_v2 import SECP256K1_ORDER
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import (encode_p2pkh_address, decode_p2pkh_address,
                            script_for_address, ScriptV2Error)
from pbtc.sighash_v2 import sign_input_v2, verify_input_v2
from pbtc.transaction import Transaction, TxInput, TxOutput

class ScriptAndSigHashV2Tests(unittest.TestCase):
    def setUp(self):
        self.key = new_private_key()
        self.pub = public_key_bytes(self.key)
        self.address = encode_p2pkh_address(self.pub)
        self.script = script_for_address(self.address)

    def make_tx(self):
        return Transaction([TxInput('12' * 32, 1)], [TxOutput(12345, self.address)])

    def test_address_round_trip_and_script(self):
        self.assertEqual(decode_p2pkh_address(self.address), __import__('pbtc.script_v2', fromlist=['hash160']).hash160(self.pub))
        self.assertEqual(len(self.script), 25)

    def test_reject_bad_checksum(self):
        bad = self.address[:-1] + ('1' if self.address[-1] != '1' else '2')
        with self.assertRaises(ScriptV2Error):
            decode_p2pkh_address(bad)

    def test_reject_wrong_network_version(self):
        with self.assertRaises(ScriptV2Error):
            decode_p2pkh_address(self.address, version=0x36)

    def test_sign_and_verify(self):
        tx = self.make_tx()
        sign_input_v2(tx, 0, self.key, 50000, self.script)
        self.assertTrue(verify_input_v2(tx, 0, 50000, self.script))

    def test_output_mutation_invalidates_signature(self):
        tx = self.make_tx()
        sign_input_v2(tx, 0, self.key, 50000, self.script)
        tx.outputs[0].value += 1
        self.assertFalse(verify_input_v2(tx, 0, 50000, self.script))

    def test_prevout_amount_is_committed(self):
        tx = self.make_tx()
        sign_input_v2(tx, 0, self.key, 50000, self.script)
        self.assertFalse(verify_input_v2(tx, 0, 50001, self.script))

    def test_reject_high_s_signature(self):
        tx = self.make_tx()
        sign_input_v2(tx, 0, self.key, 50000, self.script)
        r, s = decode_dss_signature(bytes.fromhex(tx.inputs[0].signature))
        tx.inputs[0].signature = encode_dss_signature(r, SECP256K1_ORDER - s).hex()
        self.assertFalse(verify_input_v2(tx, 0, 50000, self.script))

    def test_pubkey_must_match_prevout_script(self):
        tx = self.make_tx()
        other = new_private_key()
        other_script = script_for_address(encode_p2pkh_address(public_key_bytes(other)))
        sign_input_v2(tx, 0, self.key, 50000, self.script)
        self.assertFalse(verify_input_v2(tx, 0, 50000, other_script))

if __name__ == '__main__':
    unittest.main()
