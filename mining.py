"""Bridge the policy mempool, transactional UTXO index, and block production.

This is an engineering-testnet integration. It is NOT a frozen mainnet
consensus implementation: block serialization, header commitments, chain
reorganization, and persistent atomic chain/UTXO commits still need redesign.
"""
from __future__ import annotations
from pathlib import Path
import threading
from .block import Block
from .chain import Chain
from .consensus import subsidy
from .mempool import Mempool
from .transaction import Transaction, TxOutput
from .utxo_state import UTXOState


class MiningCoordinator:
    def __init__(self, chain: Chain, state: UTXOState, *, min_fee_rate: int = 1,
                 max_mempool_bytes: int = 5_000_000,
                 max_block_bytes: int = 1_000_000,
                 coinbase_maturity: int = 100, rebuild_state: bool = True):
        if max_block_bytes <= 0:
            raise ValueError('max_block_bytes must be positive')
        self.chain = chain
        self.state = state
        self.lock = threading.RLock()
        self.max_block_bytes = max_block_bytes
        self.coinbase_maturity = coinbase_maturity
        if rebuild_state:
            self.rebuild_utxo_index()
        self.mempool = Mempool(state, min_fee_rate=min_fee_rate,
                               max_bytes=max_mempool_bytes,
                               coinbase_maturity=coinbase_maturity)
        from .reorg import ChainReorganizer
        self.reorganizer = ChainReorganizer(self)

    def rebuild_utxo_index(self) -> None:
        """Rebuild the derived UTXO database from the currently active chain."""
        db = self.state.db
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('DELETE FROM undo')
            db.execute('DELETE FROM applied_blocks')
            db.execute('DELETE FROM utxos')
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK')
            raise
        for block in self.chain.blocks[1:]:
            self.state.connect_block(block, coinbase_maturity=self.coinbase_maturity)

    def submit(self, tx: Transaction):
        return self.mempool.add(tx, current_height=self.chain.height)

    def accept_block(self, block: Block) -> None:
        """Validate and append the next active-chain block, updating UTXO atomically.

        This is append-only testnet handling. It deliberately rejects side-chain
        blocks; fork storage and reorganization are not implemented here.
        """
        with self.lock:
            self.state.connect_block(block, coinbase_maturity=self.coinbase_maturity)
            try:
                self.chain.add_block(block)
            except Exception:
                self.state.disconnect_tip(block.hash())
                raise
            for tx in block.transactions[1:]:
                self.mempool.remove(tx.txid())

    def consider_chain(self, candidate_blocks) -> dict:
        """Consider a complete peer chain and reorganize only for greater work."""
        return self.reorganizer.consider_chain(candidate_blocks)

    def mine(self, miner_address: str) -> Block:
        """Select independent mempool transactions, mine, validate and commit."""
        with self.lock:
            return self._mine_locked(miner_address)

    def _mine_locked(self, miner_address: str) -> Block:
        selected = self.mempool.select_for_block(max_bytes=self.max_block_bytes)
        entries = {entry.txid: entry for entry in self.mempool.entries.values()}
        fees = sum(entries[tx.txid()].fee for tx in selected)
        height = self.chain.height + 1
        coinbase = Transaction([], [TxOutput(subsidy(height) + fees, miner_address)], True, str(height))
        previous = self.chain.blocks[-1]
        from .consensus import expected_bits
        bits = expected_bits(height, previous.bits,
                             [b.timestamp for b in self.chain.blocks])
        block = Block(height, previous.hash(), [coinbase, *selected], bits)
        block.mine()

        self.accept_block(block)
        return block

    def status(self) -> dict:
        return {'height': self.chain.height, 'tip': self.chain.blocks[-1].hash(),
                'utxo_count': len(self.state.all()),
                'mempool': self.mempool.snapshot()}


def open_coordinator(datadir: str | Path, **kwargs) -> MiningCoordinator:
    """Convenience factory using <datadir>/utxo.sqlite alongside Chain data."""
    datadir = Path(datadir)
    datadir.mkdir(parents=True, exist_ok=True)
    chain = Chain(datadir)
    state = UTXOState(datadir / 'utxo.sqlite')
    return MiningCoordinator(chain, state, **kwargs)
