import tempfile, unittest
from pathlib import Path
from pbtc.chain import Chain
from pbtc.block import Block
from pbtc.transaction import Transaction, TxOutput
from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.persistent_index import PersistentBlockIndex, IndexError

class PersistentIndexTests(unittest.TestCase):
    def make_block(self, height, parent, address, timestamp):
        cb=Transaction([], [TxOutput(subsidy(height), address)], True, str(height))
        b=Block(height, parent, [cb], GENESIS_BITS, timestamp=timestamp)
        b.mine()
        return b

    def test_persists_active_and_side_branches(self):
        with tempfile.TemporaryDirectory() as d:
            chain=Chain(d)
            idx=PersistentBlockIndex(Path(d)/'index.sqlite')
            genesis=chain.blocks[0]
            idx.add_block(genesis)
            a1=self.make_block(1, genesis.hash(), 'pbtc1'+'a'*40, genesis.timestamp+600)
            idx.add_block(a1)
            b1=self.make_block(1, genesis.hash(), 'pbtc1'+'b'*40, genesis.timestamp+601)
            idx.add_block(b1)
            b2=self.make_block(2, b1.hash(), 'pbtc1'+'c'*40, genesis.timestamp+1201)
            idx.add_block(b2)
            self.assertEqual(idx.active_path(), [genesis.hash(), b1.hash(), b2.hash()])
            self.assertEqual(idx.find_common(['f'*64, genesis.hash()])['hash'], genesis.hash())
            self.assertEqual([x.hash() for x in idx.blocks_after(genesis.hash())], [b1.hash(), b2.hash()])
            idx.close()
            idx=PersistentBlockIndex(Path(d)/'index.sqlite')
            self.assertEqual(idx.best_tip()['hash'], b2.hash())
            self.assertEqual(idx.get_block(b1.hash()).height, 1)
            idx.close()

    def test_rejects_unknown_parent_and_bad_height(self):
        with tempfile.TemporaryDirectory() as d:
            idx=PersistentBlockIndex(Path(d)/'index.sqlite')
            with self.assertRaises(IndexError):
                idx.add_block(self.make_block(1, 'f'*64, 'pbtc1'+'a'*40, 1700000600))
            idx.close()

if __name__ == '__main__': unittest.main()
