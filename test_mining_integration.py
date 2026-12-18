import tempfile
import unittest
from pbtc.chain import Chain
from pbtc.consensus import subsidy
from pbtc.crypto import new_private_key, public_key_bytes, address_from_pubkey
from pbtc.mining import MiningCoordinator, open_coordinator
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.utxo_state import UTXOState


class MiningIntegrationTests(unittest.TestCase):
    def test_mempool_transaction_is_included_and_state_commits(self):
        with tempfile.TemporaryDirectory() as d:
            chain = Chain(d)
            miner_key = new_private_key()
            miner = address_from_pubkey(public_key_bytes(miner_key))
            first = chain.mine_block(miner)
            state = UTXOState(d + '/utxo.sqlite')
            coordinator = MiningCoordinator(chain, state, min_fee_rate=0,
                                            coinbase_maturity=0)
            receiver_key = new_private_key()
            receiver = address_from_pubkey(public_key_bytes(receiver_key))
            spend = Transaction([TxInput(first.transactions[0].txid(), 0)],
                                [TxOutput(subsidy(1) - 123, receiver)])
            spend.sign_input(0, miner_key)
            entry = coordinator.submit(spend)
            self.assertEqual(entry.fee, 123)

            block = coordinator.mine(miner)
            self.assertEqual(block.height, 2)
            self.assertEqual([tx.txid() for tx in block.transactions[1:]], [spend.txid()])
            self.assertEqual(coordinator.mempool.snapshot()['transactions'], 0)
            self.assertIsNone(state.get(first.transactions[0].txid(), 0))
            self.assertIsNotNone(state.get(spend.txid(), 0))
            self.assertEqual(block.transactions[0].outputs[0].value,
                             subsidy(2) + 123)
            state.close()

    def test_coinbase_txids_are_unique_across_heights(self):
        with tempfile.TemporaryDirectory() as d:
            coordinator = open_coordinator(d, coinbase_maturity=0)
            key = new_private_key()
            address = address_from_pubkey(public_key_bytes(key))
            first = coordinator.mine(address)
            second = coordinator.mine(address)
            self.assertNotEqual(first.transactions[0].txid(), second.transactions[0].txid())
            coordinator.state.close()

    def test_restart_rebuilds_utxo_index_from_chain(self):
        with tempfile.TemporaryDirectory() as d:
            chain = Chain(d)
            key = new_private_key()
            address = address_from_pubkey(public_key_bytes(key))
            chain.mine_block(address)
            state = UTXOState(d + '/utxo.sqlite')
            coordinator = MiningCoordinator(chain, state, coinbase_maturity=0)
            self.assertEqual(len(state.all()), 1)
            coordinator.rebuild_utxo_index()
            self.assertEqual(len(state.all()), 1)
            state.close()


if __name__ == '__main__':
    unittest.main()
