"""Validated full-chain comparison and active-chain reorganization for PBTC testnet.

This is an engineering implementation. It relies on the current PBTC block and
transaction encodings and is not a production-ready consensus engine.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from .block import Block, target_from_bits
from .chainwork import block_proof
from .consensus import POW_LIMIT, expected_bits
from .mempool import Mempool
from .utxo_state import UTXOState


class ReorgError(ValueError):
    pass


class ChainReorganizer:
    def __init__(self, coordinator):
        self.coordinator = coordinator

    @staticmethod
    def _work(blocks) -> int:
        total = 0
        for block in blocks:
            total += block_proof(block.bits, pow_limit=POW_LIMIT)
        return total

    @staticmethod
    def _validate_header_sequence(blocks):
        if not blocks:
            raise ReorgError('candidate chain is empty')
        if blocks[0].height != 0 or blocks[0].prev_hash != '0' * 64:
            raise ReorgError('candidate chain has invalid genesis position')
        for height, block in enumerate(blocks):
            if block.height != height:
                raise ReorgError('candidate heights are not contiguous')
            if height == 0:
                continue
            parent = blocks[height - 1]
            if block.prev_hash != parent.hash():
                raise ReorgError('candidate parent hash mismatch')
            timestamps = [b.timestamp for b in blocks[:height]]
            required_bits = expected_bits(height, parent.bits, timestamps)
            if block.bits != required_bits:
                raise ReorgError('candidate difficulty bits mismatch')
            if int(block.hash(), 16) > target_from_bits(block.bits):
                raise ReorgError('candidate proof of work is insufficient')

    def consider_chain(self, candidate_blocks) -> dict:
        """Switch to a fully supplied candidate chain only if it has more work.

        The candidate must include the configured genesis block. Validation is
        performed against a temporary SQLite UTXO snapshot before live state is
        changed. The live SQLite state is then replaced from that validated copy.
        """
        c = self.coordinator
        with c.lock:
            candidate = list(candidate_blocks)
            active = list(c.chain.blocks)
            if not candidate:
                raise ReorgError('candidate chain is empty')
            self._validate_header_sequence(candidate)
            if candidate[0].hash() != active[0].hash():
                raise ReorgError('candidate genesis does not match this network')

            common = -1
            for i, (old, new) in enumerate(zip(active, candidate)):
                if old.hash() != new.hash():
                    break
                common = i
            if common < 0:
                raise ReorgError('candidate has no common genesis')
            if common == len(active) - 1 and len(candidate) <= len(active):
                return {'changed': False, 'reason': 'candidate is not longer than active prefix',
                        'height': c.chain.height}

            candidate_work = self._work(candidate)
            active_work = self._work(active)
            if candidate_work <= active_work:
                return {'changed': False, 'reason': 'candidate chainwork is not greater',
                        'height': c.chain.height, 'active_chainwork': str(active_work),
                        'candidate_chainwork': str(candidate_work)}

            fork_height = common
            disconnect = list(reversed(active[fork_height + 1:]))
            connect = candidate[fork_height + 1:]
            if not connect:
                return {'changed': False, 'reason': 'no replacement blocks', 'height': c.chain.height}

            # Validate the complete state transition on an isolated SQLite copy.
            with tempfile.TemporaryDirectory(prefix='pbtc-reorg-') as tmp:
                temp_state = UTXOState(Path(tmp) / 'candidate-utxo.sqlite')
                try:
                    c.state.db.backup(temp_state.db)
                    for old_block in disconnect:
                        temp_state.disconnect_tip(old_block.hash())
                    parent = candidate[fork_height]
                    for block in connect:
                        if block.prev_hash != parent.hash() or block.height != parent.height + 1:
                            raise ReorgError('replacement branch is not contiguous')
                        temp_state.connect_block(block, coinbase_maturity=c.coinbase_maturity)
                        parent = block

                    # Save old active-chain bytes logically so an in-process error
                    # can restore the chain if the state snapshot copy fails.
                    old_blocks = c.chain.blocks
                    c.chain.blocks = candidate
                    try:
                        c.chain._save()
                        temp_state.db.backup(c.state.db)
                    except Exception:
                        c.chain.blocks = old_blocks
                        c.chain._save()
                        raise
                finally:
                    temp_state.close()

            # Rebuild relay policy from the new confirmed UTXO set. The existing
            # mempool intentionally does not support unconfirmed parent packages.
            old_pool = c.mempool
            disconnected_txs = [tx for b in disconnect for tx in b.transactions[1:]]
            prior_pool_txs = [entry.tx for entry in old_pool.entries.values()]
            included = {tx.txid() for b in connect for tx in b.transactions[1:]}
            c.mempool = Mempool(c.state, min_fee_rate=old_pool.min_fee_rate,
                                max_bytes=old_pool.max_bytes,
                                coinbase_maturity=old_pool.coinbase_maturity)
            seen_txids = set()
            for tx in disconnected_txs + prior_pool_txs:
                if tx.txid() in seen_txids:
                    continue
                seen_txids.add(tx.txid())
                if tx.txid() not in included:
                    try:
                        c.mempool.add(tx, current_height=c.chain.height)
                    except Exception:
                        # A transaction may no longer be valid on the winning branch.
                        pass
            return {'changed': True, 'fork_height': fork_height,
                    'disconnected_blocks': len(disconnect), 'connected_blocks': len(connect),
                    'height': c.chain.height, 'tip': c.chain.blocks[-1].hash(),
                    'active_chainwork': str(candidate_work)}
