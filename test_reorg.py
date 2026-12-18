import tempfile
import unittest

from pbtc.block import Block
from pbtc.chain import Chain
from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.mining import MiningCoordinator
from pbtc.p2p_v2 import P2PConfig, P2PNode, sync_from_peer
from pbtc.transaction import Transaction, TxOutput
from pbtc.utxo_state import UTXOState


def make_branch(genesis, count, tag):
    blocks = [genesis]
    parent = genesis
    for height in range(1, count + 1):
        cb = Transaction([], [TxOutput(subsidy(height), f'pbtc1{tag}{height}')], True, str(height))
        block = Block(height, parent.hash(), [cb], GENESIS_BITS,
                      timestamp=1700000000 + height * 600 + (1 if tag == 'b' else 0))
        block.mine()
        blocks.append(block)
        parent = block
    return blocks


class ReorgTests(unittest.TestCase):
    def make_coordinator(self, path):
        chain = Chain(path)
        state = UTXOState(f'{path}/utxo.sqlite')
        return MiningCoordinator(chain, state, coinbase_maturity=0)

    def test_switches_to_greater_work_branch_and_updates_utxo(self):
        with tempfile.TemporaryDirectory() as d:
            c = self.make_coordinator(d)
            c.mine('pbtc1active1')
            c.mine('pbtc1active2')
            old_tip = c.chain.blocks[-1].hash()
            old_first_coinbase = c.chain.blocks[1].transactions[0].txid()
            candidate = make_branch(c.chain.blocks[0], 3, 'b')
            result = c.consider_chain(candidate)
            self.assertTrue(result['changed'])
            self.assertEqual(c.chain.height, 3)
            self.assertNotEqual(c.chain.blocks[-1].hash(), old_tip)
            self.assertIn(f"{candidate[3].transactions[0].txid()}:0", c.state.all())
            self.assertNotIn(f"{old_first_coinbase}:0", c.state.all())
            c.state.close()

    def test_rejects_invalid_candidate_without_mutating_active_chain(self):
        with tempfile.TemporaryDirectory() as d:
            c = self.make_coordinator(d)
            c.mine('pbtc1active')
            before = [b.hash() for b in c.chain.blocks]
            candidate = make_branch(c.chain.blocks[0], 3, 'b')
            candidate[2].prev_hash = 'f' * 64
            with self.assertRaises(ValueError):
                c.consider_chain(candidate)
            self.assertEqual([b.hash() for b in c.chain.blocks], before)
            c.state.close()

    def test_peer_sync_uses_chainwork_reorganization(self):
        with tempfile.TemporaryDirectory() as d:
            local = self.make_coordinator(f'{d}/local')
            remote = self.make_coordinator(f'{d}/remote')
            local.mine('pbtc1local1')
            remote.chain.blocks = [remote.chain.blocks[0], *make_branch(remote.chain.blocks[0], 3, 'b')[1:]]
            remote.chain._save()
            remote.rebuild_utxo_index()
            node = P2PNode(remote, P2PConfig(host='127.0.0.1', port=0))
            address = node.start()
            try:
                added = sync_from_peer(local, address)
                self.assertEqual(added, 2)
                self.assertEqual(local.chain.height, 3)
                self.assertEqual(local.chain.blocks[-1].hash(), remote.chain.blocks[-1].hash())
            finally:
                node.stop()
                local.state.close()
                remote.state.close()


if __name__ == '__main__':
    unittest.main()
