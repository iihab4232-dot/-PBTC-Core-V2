"""PBTC V2 testnet miner with optional independent mempool transactions.

Difficulty and Median Time Past remain explicit operator inputs. This is not
an activated mainnet miner and does not derive final consensus parameters.
"""
from __future__ import annotations
import time

from .consensus import subsidy
from .consensus_v2 import BlockHeaderV2, BlockV2, block_merkle_root
from .transaction import Transaction, TxOutput
from .v2_state_db import V2StateDB


class V2MiningError(ValueError):
    pass


def mine_coinbase_block(
    db: V2StateDB, address: str, *, expected_bits: int,
    median_time_past: int, timestamp: int | None = None,
    now: int | None = None, max_nonce: int = 5_000_000,
    coinbase_maturity: int = 100, mempool=None,
) -> dict:
    """Mine and atomically connect a V2 block; optional mempool is testnet-only."""
    if not isinstance(db, V2StateDB):
        raise V2MiningError('db must be a V2StateDB')
    if not isinstance(expected_bits, int) or isinstance(expected_bits, bool):
        raise V2MiningError('expected_bits must be an integer')
    if not isinstance(median_time_past, int) or isinstance(median_time_past, bool) or median_time_past < 0:
        raise V2MiningError('median_time_past must be a non-negative integer')
    if not isinstance(max_nonce, int) or isinstance(max_nonce, bool) or not 1 <= max_nonce <= 0xffffffff:
        raise V2MiningError('max_nonce must be between 1 and 2^32-1')
    if not isinstance(coinbase_maturity, int) or isinstance(coinbase_maturity, bool) or coinbase_maturity < 0:
        raise V2MiningError('coinbase_maturity must be a non-negative integer')

    tip = db.tip()
    height = tip['height'] + 1
    block_time = int(time.time()) if timestamp is None else timestamp
    if not isinstance(block_time, int) or isinstance(block_time, bool) or not 0 <= block_time <= 0xffffffff:
        raise V2MiningError('timestamp must be a uint32 integer')
    if block_time <= median_time_past:
        raise V2MiningError('timestamp must exceed Median Time Past')

    selected = mempool.entries() if mempool is not None else []
    transactions = [entry.tx for entry in selected]
    # Block validator rechecks the complete ordered transition against chain UTXOs.
    from .tx_validation_v2 import validate_and_apply_block_v2
    from .script_v2 import script_for_address
    from .tx_validation_v2 import TxValidationV2Error
    try:
        preview = validate_and_apply_block_v2(
            [Transaction([], [TxOutput(0, address)], True, str(height)), *transactions],
            db.utxo_snapshot(), height=height, coinbase_maturity=coinbase_maturity)
    except (TxValidationV2Error, ValueError) as exc:
        raise V2MiningError(f'mempool selection failed block validation: {exc}') from exc
    fees = preview.fees
    coinbase = Transaction([], [TxOutput(subsidy(height) + fees, address)], True, str(height))
    block_transactions = [coinbase, *transactions]
    root = block_merkle_root([tx.txid_v2() for tx in block_transactions])

    found = False
    for nonce in range(max_nonce):
        header = BlockHeaderV2(2, tip['hash'], root, block_time, expected_bits, nonce)
        if header.check_pow():
            block = BlockV2(header, block_transactions)
            found = True
            break
    if not found:
        raise V2MiningError('nonce search exhausted; block was not committed')

    result = db.connect_block(
        block, height=height, expected_bits=expected_bits,
        median_time_past=median_time_past,
        now=int(time.time()) if now is None else now,
        coinbase_maturity=coinbase_maturity)
    if mempool is not None:
        mempool.remove_confirmed([entry.txid for entry in selected])
    return {**result, 'nonce': header.nonce, 'timestamp': block_time,
            'tx_count': len(block.transactions), 'fees_collected': fees,
            'mode': 'mempool-testnet' if mempool is not None else 'coinbase-only-testnet'}
