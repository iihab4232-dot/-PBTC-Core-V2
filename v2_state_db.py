"""Atomic SQLite state engine for the experimental PBTC V2 block format.

This is a single-canonical-chain integration milestone. It atomically commits
one validated V2 block and its resulting UTXO set in one SQLite transaction.
It does NOT yet implement side-chain storage, reorgs, finalized mainnet params,
or peer-to-peer activation.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .block import target_from_bits
from .consensus import POW_LIMIT, MAX_MONEY
from .consensus_v2 import BlockV2, BlockHeaderV2, ConsensusV2Error
from .tx_validation_v2 import UTXOEntryV2, validate_and_apply_block_v2

ZERO_HASH = "00" * 32


class V2StateError(ValueError):
    pass


def block_work(bits: int) -> int:
    target = target_from_bits(bits)
    if target <= 0 or target > POW_LIMIT:
        raise V2StateError("target outside proof-of-work limit")
    return (1 << 256) // (target + 1)


class V2StateDB:
    """Persistent atomic state for a single active V2 chain."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30.0, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def _initialize(self):
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chain_meta (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    height INTEGER NOT NULL,
                    tip_hash TEXT NOT NULL,
                    chainwork TEXT NOT NULL
                );
                INSERT OR IGNORE INTO chain_meta VALUES(1, 0, '0000000000000000000000000000000000000000000000000000000000000000', '0');
                CREATE TABLE IF NOT EXISTS v2_blocks (
                    height INTEGER PRIMARY KEY,
                    block_hash TEXT NOT NULL UNIQUE,
                    prev_hash TEXT NOT NULL,
                    bits INTEGER NOT NULL,
                    timestamp INTEGER NOT NULL,
                    chainwork TEXT NOT NULL,
                    raw BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v2_utxos (
                    txid TEXT NOT NULL,
                    vout INTEGER NOT NULL,
                    value INTEGER NOT NULL CHECK(value >= 0 AND value <= 2100000000000000),
                    script_pubkey BLOB NOT NULL,
                    height INTEGER NOT NULL,
                    coinbase INTEGER NOT NULL CHECK(coinbase IN (0,1)),
                    PRIMARY KEY(txid, vout)
                );
                CREATE INDEX IF NOT EXISTS v2_utxos_height_idx ON v2_utxos(height);
            """)

    def tip(self) -> dict:
        with self._connect() as db:
            row = db.execute("SELECT height, tip_hash, chainwork FROM chain_meta WHERE singleton=1").fetchone()
        return {"height": row[0], "hash": row[1], "chainwork": int(row[2])}

    def utxo_snapshot(self) -> dict:
        with self._connect() as db:
            rows = db.execute("SELECT txid,vout,value,script_pubkey,height,coinbase FROM v2_utxos").fetchall()
        return {(r[0], r[1]): UTXOEntryV2(r[2], bytes(r[3]), r[4], bool(r[5])) for r in rows}

    def get_block(self, height: int) -> bytes | None:
        with self._connect() as db:
            row = db.execute("SELECT raw FROM v2_blocks WHERE height=?", (height,)).fetchone()
        return bytes(row[0]) if row else None

    def get_block_hash(self, height: int) -> str | None:
        if not isinstance(height, int) or isinstance(height, bool) or height < 1:
            return None
        with self._connect() as db:
            row = db.execute("SELECT block_hash FROM v2_blocks WHERE height=?", (height,)).fetchone()
        return row[0] if row else None

    def utxo_count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM v2_utxos").fetchone()[0])

    def get_utxo(self, txid: str, vout: int) -> dict | None:
        if not isinstance(txid, str) or len(txid) != 64 or not isinstance(vout, int) or isinstance(vout, bool) or vout < 0:
            return None
        try:
            bytes.fromhex(txid)
        except ValueError:
            return None
        with self._connect() as db:
            row = db.execute(
                "SELECT value,script_pubkey,height,coinbase FROM v2_utxos WHERE txid=? AND vout=?",
                (txid.lower(), vout)).fetchone()
        if row is None:
            return None
        return {"value": row[0], "script_pubkey": bytes(row[1]).hex(),
                "height": row[2], "coinbase": bool(row[3])}

    def connect_block(self, block: BlockV2, *, height: int, expected_bits: int,
                      median_time_past: int, now: int | None = None,
                      coinbase_maturity: int = 100) -> dict:
        """Validate and atomically persist a V2 block on the active tip.

        `expected_bits` and `median_time_past` must be derived by the caller from
        the frozen network consensus rules. They are explicit inputs here to
        avoid silently treating the draft retarget function as final consensus.
        """
        if not isinstance(block, BlockV2):
            raise V2StateError("expected BlockV2")
        header = block.header
        if header.version != 2:
            raise V2StateError("unsupported V2 block header version")
        if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
            raise V2StateError("height must be a positive integer")
        if header.bits != expected_bits:
            raise V2StateError("header difficulty does not match expected bits")
        if header.timestamp <= median_time_past:
            raise V2StateError("block timestamp must exceed Median Time Past")
        current_time = int(time.time()) if now is None else int(now)
        if header.timestamp > current_time + 2 * 60 * 60:
            raise V2StateError("block timestamp too far in the future")
        try:
            block.validate_commitment()
            if not header.check_pow():
                raise V2StateError("invalid proof of work")
            raw = block.serialize()
            block_hash = header.hash()
            work = block_work(header.bits)
        except (ConsensusV2Error, ValueError) as exc:
            if isinstance(exc, V2StateError):
                raise
            raise V2StateError(f"invalid V2 block: {exc}") from exc

        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            meta = db.execute("SELECT height,tip_hash,chainwork FROM chain_meta WHERE singleton=1").fetchone()
            tip_height, tip_hash, old_work = meta
            if height != tip_height + 1:
                raise V2StateError("block height does not extend active tip")
            if header.prev_hash != tip_hash:
                raise V2StateError("block does not extend active tip")
            if db.execute("SELECT 1 FROM v2_blocks WHERE block_hash=?", (block_hash,)).fetchone():
                raise V2StateError("duplicate block")

            rows = db.execute("SELECT txid,vout,value,script_pubkey,height,coinbase FROM v2_utxos").fetchall()
            snapshot = {(r[0], r[1]): UTXOEntryV2(r[2], bytes(r[3]), r[4], bool(r[5])) for r in rows}
            result = validate_and_apply_block_v2(
                block.transactions, snapshot, height=height,
                coinbase_maturity=coinbase_maturity)

            new_work = int(old_work) + work
            db.execute("INSERT INTO v2_blocks(height,block_hash,prev_hash,bits,timestamp,chainwork,raw) VALUES(?,?,?,?,?,?,?)",
                       (height, block_hash, header.prev_hash, header.bits,
                        header.timestamp, str(new_work), sqlite3.Binary(raw)))
            db.execute("DELETE FROM v2_utxos")
            db.executemany(
                "INSERT INTO v2_utxos(txid,vout,value,script_pubkey,height,coinbase) VALUES(?,?,?,?,?,?)",
                [(txid, vout, entry.value, sqlite3.Binary(entry.script_pubkey),
                  entry.height, int(entry.coinbase))
                 for (txid, vout), entry in result.utxos.items()])
            db.execute("UPDATE chain_meta SET height=?,tip_hash=?,chainwork=? WHERE singleton=1",
                       (height, block_hash, str(new_work)))
            db.commit()
            return {"height": height, "hash": block_hash,
                    "chainwork": new_work, "utxo_count": len(result.utxos),
                    "fees": result.fees}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def audit(self) -> dict:
        """Return basic structural consistency checks; not a full chain audit."""
        with self._connect() as db:
            meta = db.execute("SELECT height,tip_hash,chainwork FROM chain_meta WHERE singleton=1").fetchone()
            count, max_height = db.execute("SELECT COUNT(*),COALESCE(MAX(height),0) FROM v2_blocks").fetchone()
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            tip_row = db.execute("SELECT block_hash,chainwork FROM v2_blocks WHERE height=?", (meta[0],)).fetchone() if meta[0] else None
        consistent = (integrity == "ok" and count == meta[0] and max_height == meta[0]
                      and ((meta[0] == 0 and meta[1] == ZERO_HASH) or
                           (tip_row is not None and tip_row[0] == meta[1] and tip_row[1] == meta[2])))
        return {"ok": bool(consistent), "sqlite_integrity": integrity,
                "height": meta[0], "stored_blocks": count,
                "tip_hash": meta[1], "chainwork": int(meta[2])}
