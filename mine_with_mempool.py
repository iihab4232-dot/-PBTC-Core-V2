#!/usr/bin/env python3
"""Mine a PBTC engineering-testnet block including eligible mempool entries."""
import argparse
from pbtc.mining import open_coordinator

p = argparse.ArgumentParser()
p.add_argument('--datadir', default='./data')
p.add_argument('--address', required=True)
p.add_argument('--blocks', type=int, default=1)
p.add_argument('--coinbase-maturity', type=int, default=100)
a = p.parse_args()
if a.blocks < 1:
    p.error('--blocks must be >= 1')
node = open_coordinator(a.datadir, coinbase_maturity=a.coinbase_maturity)
try:
    for _ in range(a.blocks):
        block = node.mine(a.address)
        print(block.height, block.hash(), len(block.transactions) - 1)
    print(node.status())
finally:
    node.state.close()
