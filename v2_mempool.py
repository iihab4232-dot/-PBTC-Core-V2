"""In-memory PBTC V2 testnet mempool for independent confirmed-UTXO spends.

This first mempool deliberately rejects unconfirmed-parent dependencies. It
validates each submitted TX2 against the current chain UTXO snapshot and tracks
reserved outpoints to prevent mempool double spends. It is not a network relay
or a persistent/mainnet mempool.
"""
from __future__ import annotations
from dataclasses import dataclass
from threading import RLock

from .transaction import Transaction, TxOutput
from .tx_validation_v2 import validate_and_apply_block_v2, TxValidationV2Error
from .txcodec_v2 import serialize_transaction


class V2MempoolError(ValueError):
    pass


@dataclass(frozen=True)
class MempoolEntryV2:
    tx: Transaction
    txid: str
    fee: int
    size: int


class V2Mempool:
    def __init__(self, db, validation_address: str, *, coinbase_maturity: int = 100):
        self.db = db
        self.validation_address = validation_address
        self.coinbase_maturity = coinbase_maturity
        self._entries: dict[str, MempoolEntryV2] = {}
        self._spent: dict[tuple[str, int], str] = {}
        self._lock = RLock()

    def submit(self, tx: Transaction) -> dict:
        if not isinstance(tx, Transaction) or tx.coinbase:
            raise V2MempoolError('only ordinary PBTC-TX2 transactions can enter the mempool')
        try:
            raw = serialize_transaction(tx)
            txid = tx.txid_v2()
        except Exception as exc:
            raise V2MempoolError(f'invalid PBTC-TX2 encoding: {exc}') from exc
        with self._lock:
            if txid in self._entries:
                raise V2MempoolError('transaction already exists in mempool')
            outpoints = [(item.txid, item.vout) for item in tx.inputs]
            if len(set(outpoints)) != len(outpoints):
                raise V2MempoolError('duplicate input outpoint')
            for outpoint in outpoints:
                if outpoint in self._spent:
                    raise V2MempoolError('mempool double spend: input already reserved')
            height = self.db.tip()['height'] + 1
            coinbase = Transaction([], [TxOutput(0, self.validation_address)], True, str(height))
            try:
                result = validate_and_apply_block_v2(
                    [coinbase, tx], self.db.utxo_snapshot(), height=height,
                    coinbase_maturity=self.coinbase_maturity)
            except (TxValidationV2Error, ValueError) as exc:
                raise V2MempoolError(str(exc)) from exc
            entry = MempoolEntryV2(tx, txid, result.fees, len(raw))
            self._entries[txid] = entry
            for outpoint in outpoints:
                self._spent[outpoint] = txid
            return {'txid': txid, 'fee': entry.fee, 'size': entry.size,
                    'fee_rate': entry.fee / max(entry.size, 1), 'mempool_size': len(self._entries)}

    def entries(self) -> list[MempoolEntryV2]:
        with self._lock:
            # Fee-rate descending, deterministic txid tie-break.
            return sorted(self._entries.values(), key=lambda e: (-e.fee / max(e.size, 1), e.txid))

    def remove_confirmed(self, txids) -> None:
        with self._lock:
            for txid in txids:
                entry = self._entries.pop(txid, None)
                if entry:
                    for item in entry.tx.inputs:
                        self._spent.pop((item.txid, item.vout), None)

    def __len__(self):
        with self._lock:
            return len(self._entries)
