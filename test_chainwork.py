import unittest
from pbtc.chainwork import HeaderIndex
from pbtc.consensus import GENESIS_BITS, POW_LIMIT

class HeaderIndexTests(unittest.TestCase):
    def test_selects_greatest_cumulative_work_branch(self):
        idx=HeaderIndex(POW_LIMIT)
        idx.add('g',None,0,GENESIS_BITS,1000)
        idx.add('a','g',1,GENESIS_BITS,1600)
        idx.add('b','g',1,GENESIS_BITS,1700)
        idx.add('b2','b',2,GENESIS_BITS,2300)
        self.assertEqual(idx.active_path(),['g','b','b2'])
        self.assertEqual(idx.best_tip().height,2)

    def test_rejects_unknown_parent(self):
        idx=HeaderIndex(POW_LIMIT)
        with self.assertRaises(ValueError): idx.add('x','missing',1,GENESIS_BITS,1000)

if __name__=='__main__': unittest.main()
