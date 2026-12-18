"""Policy-layer mempool for PBTC engineering testnet.

This module is deliberately not consensus: nodes may configure different relay
policy. It accepts only transactions spending confirmed UTXOs; unconfirmed
parent/child packages and replacement-by-fee are not implemented.
"""
from __future__ import annotations
import json
import threading
from dataclasses import dataclass
from .consensus import MAX_MONEY
from .crypto import address_from_pubkey
from .utxo_state import UTXOState


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


class MempoolError(ValueError):
    pass


@dataclass(frozen=True)
class MempoolEntry:
    tx: object
    txid: str
    fee: int
    size: int
    added_at: int


class Mempool:
    def __init__(self, state: UTXOState, *, min_fee_rate: int = 1,
                 max_bytes: int = 5_000_000, coinbase_maturity: int = 100):
        if min_fee_rate < 0 or max_bytes <= 0 or coinbase_maturity < 0:
            raise ValueError("invalid mempool policy")
        self.state = state
        self.min_fee_rate = min_fee_rate  # smallest units per serialized byte
        self.max_bytes = max_bytes
        self.coinbase_maturity = coinbase_maturity
        self.entries: dict[str, MempoolEntry] = {}
        self.spent: dict[tuple[str, int], str] = {}
        self.total_bytes = 0
        self.lock = threading.RLock()

    def add(self, tx, *, current_height: int) -> MempoolEntry:
        import time
        with self.lock:
            if getattr(tx, "coinbase", False) or not tx.inputs or not tx.outputs:
                raise MempoolError("coinbase or structurally empty transaction is not accepted")
            txid = tx.txid()
            if txid in self.entries:
                raise MempoolError("transaction already in mempool")
            raw = _canonical(tx.to_obj())
            size = len(raw)
            if size > self.max_bytes or self.total_bytes + size > self.max_bytes:
                raise MempoolError("mempool capacity exceeded")

            seen: set[tuple[str, int]] = set()
            total_in = 0
            resolved = []
            for index, txin in enumerate(tx.inputs):
                outpoint = (txin.txid, txin.vout)
                if outpoint in seen:
                    raise MempoolError("duplicate input")
                seen.add(outpoint)
                if outpoint in self.spent:
                    raise MempoolError("conflicting transaction already spends this outpoint")
                prev = self.state.get(*outpoint)
                if prev is None:
                    raise MempoolError("input is not a confirmed unspent output")
                if prev["coinbase"] and current_height + 1 - prev["height"] < self.coinbase_maturity:
                    raise MempoolError("coinbase output is immature")
                try:
                    pub = bytes.fromhex(txin.pubkey)
                except (TypeError, ValueError):
                    raise MempoolError("invalid public key encoding")
                if address_from_pubkey(pub) != prev["address"] or not tx.verify_input(index):
                    raise MempoolError("input ownership or signature verification failed")
                total_in += prev["value"]
                resolved.append(outpoint)

            if any(not isinstance(o.value, int) or o.value < 0 or o.value > MAX_MONEY
                   or not isinstance(o.address, str) or not o.address for o in tx.outputs):
                raise MempoolError("invalid output")
            total_out = sum(o.value for o in tx.outputs)
            if total_out > total_in or total_out > MAX_MONEY:
                raise MempoolError("outputs exceed inputs or money range")
            fee = total_in - total_out
            if fee < self.min_fee_rate * size:
                raise MempoolError("fee below configured relay minimum")

            entry = MempoolEntry(tx=tx, txid=txid, fee=fee, size=size, added_at=int(time.time()))
            self.entries[txid] = entry
            self.total_bytes += size
            for outpoint in resolved:
                self.spent[outpoint] = txid
            return entry

    def remove(self, txid: str) -> bool:
        with self.lock:
            entry = self.entries.pop(txid, None)
            if entry is None:
                return False
            self.total_bytes -= entry.size
            for txin in entry.tx.inputs:
                outpoint = (txin.txid, txin.vout)
                if self.spent.get(outpoint) == txid:
                    del self.spent[outpoint]
            return True

    def select_for_block(self, *, max_bytes: int) -> list:
        """Return a deterministic fee-rate ordered set; dependencies are unsupported."""
        if max_bytes < 0:
            raise ValueError("max_bytes must be non-negative")
        with self.lock:
            ordered = sorted(self.entries.values(),
                             key=lambda e: (-(e.fee / max(e.size, 1)), -e.fee, e.txid))
            selected, used = [], 0
            for entry in ordered:
                if used + entry.size <= max_bytes:
                    selected.append(entry.tx)
                    used += entry.size
            return selected

    def snapshot(self) -> dict:
        with self.lock:
            return {"transactions": len(self.entries), "bytes": self.total_bytes,
                    "txids": sorted(self.entries)}
