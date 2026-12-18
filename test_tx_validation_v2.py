import unittest
from pbtc.consensus import subsidy
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import encode_p2pkh_address, script_for_address
from pbtc.sighash_v2 import sign_input_v2
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.tx_validation_v2 import (UTXOEntryV2, TxValidationV2Error,
                                   validate_and_apply_block_v2)

class TransactionValidationV2Tests(unittest.TestCase):
    def setUp(self):
        self.key = new_private_key()
        self.address = encode_p2pkh_address(public_key_bytes(self.key))
        self.script = script_for_address(self.address)
        self.receiver_key = new_private_key()
        self.receiver = encode_p2pkh_address(public_key_bytes(self.receiver_key))

    def coinbase(self, height, amount=None):
        return Transaction([], [TxOutput(subsidy(height) if amount is None else amount,
                                         self.address)], True, str(height))

    def spend(self, txid, value, out_value=None, vout=0):
        tx = Transaction([TxInput(txid, vout)],
                         [TxOutput(value-100 if out_value is None else out_value, self.receiver)])
        sign_input_v2(tx, 0, self.key, value, self.script)
        return tx

    def test_valid_block_transition_and_fee(self):
        prev = ('11'*32, 0)
        state = {prev: UTXOEntryV2(100_000, self.script, 1, False)}
        spend = self.spend(prev[0], 100_000)
        result = validate_and_apply_block_v2([self.coinbase(2, subsidy(2)+100), spend],
                                             state, height=2, coinbase_maturity=0)
        self.assertEqual(result.fees, 100)
        self.assertNotIn(prev, result.utxos)
        self.assertIn((spend.txid_v2(), 0), result.utxos)
        self.assertEqual(state[prev].value, 100_000)  # input snapshot unchanged

    def test_reject_invalid_signature_without_mutating_snapshot(self):
        prev = ('22'*32, 0)
        state = {prev: UTXOEntryV2(100_000, self.script, 1, False)}
        spend = self.spend(prev[0], 100_000)
        spend.outputs[0].value += 1
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(2), spend], state,
                                        height=2, coinbase_maturity=0)
        self.assertIn(prev, state)

    def test_reject_overspend(self):
        prev = ('33'*32, 0)
        state = {prev: UTXOEntryV2(100_000, self.script, 1, False)}
        spend = self.spend(prev[0], 100_000, out_value=100_001)
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(2), spend], state,
                                        height=2, coinbase_maturity=0)

    def test_reject_immature_coinbase(self):
        prev = ('44'*32, 0)
        state = {prev: UTXOEntryV2(100_000, self.script, 2, True)}
        spend = self.spend(prev[0], 100_000)
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(3), spend], state, height=3)

    def test_reject_coinbase_overpayment(self):
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(1, subsidy(1)+1)], {}, height=1)

    def test_reject_duplicate_inputs(self):
        prev = ('55'*32, 0)
        tx = Transaction([TxInput(prev[0],0), TxInput(prev[0],0)],
                         [TxOutput(1,self.receiver)])
        sign_input_v2(tx, 0, self.key, 100_000, self.script)
        sign_input_v2(tx, 1, self.key, 100_000, self.script)
        state = {prev: UTXOEntryV2(100_000,self.script,1,False)}
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(2),tx],state,height=2,coinbase_maturity=0)

    def test_reject_legacy_address(self):
        bad = Transaction([], [TxOutput(subsidy(1), 'pbtc1'+'1'*40)], True, '1')
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([bad], {}, height=1)

    def test_reject_multiple_coinbase(self):
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([self.coinbase(1),self.coinbase(1)],{},height=1)

    def test_reject_bad_height_commitment(self):
        bad = Transaction([], [TxOutput(subsidy(1), self.address)], True, '999')
        with self.assertRaises(TxValidationV2Error):
            validate_and_apply_block_v2([bad], {}, height=1)

if __name__ == '__main__':
    unittest.main()
