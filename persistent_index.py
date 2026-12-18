"""Persistent side-branch/header index for PBTC engineering testnet.

Stores complete block payloads and cumulative work in SQLite. It is a durable
index layer, not yet wired into the active-chain/UTXO commit transaction.
"""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from .block import Block, target_from_bits, bits_from_target
from .chainwork import block_proof
from .consensus import POW_LIMIT, expected_bits


class IndexError(ValueError):
    pass


class PersistentBlockIndex:
    def __init__(self, path: str | Path, *, pow_limit: int = POW_LIMIT):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.pow_limit = pow_limit
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS block_index(
          hash TEXT PRIMARY KEY, parent TEXT, height INTEGER NOT NULL,
          bits INTEGER NOT NULL, timestamp INTEGER NOT NULL,
          chainwork TEXT NOT NULL, payload TEXT NOT NULL,
          FOREIGN KEY(parent) REFERENCES block_index(hash));
        CREATE INDEX IF NOT EXISTS block_index_parent ON block_index(parent);
        CREATE INDEX IF NOT EXISTS block_index_height ON block_index(height);
        CREATE TABLE IF NOT EXISTS index_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')

    def close(self):
        self.db.close()

    def _row(self, block_hash):
        return self.db.execute(
            'SELECT hash,parent,height,bits,timestamp,chainwork,payload FROM block_index WHERE hash=?',
            (block_hash,)).fetchone()

    def add_block(self, block: Block) -> dict:
        """Validate linkage, expected bits, MTP, PoW and persist full block."""
        h = block.hash()
        existing = self._row(h)
        if existing:
            return self._record(existing)
        if not isinstance(block.height, int) or block.height < 0:
            raise IndexError('invalid block height')
        try:
            target = target_from_bits(block.bits)
        except Exception as exc:
            raise IndexError('invalid compact target') from exc
        if target <= 0 or target > self.pow_limit or bits_from_target(target) != block.bits:
            raise IndexError('non-canonical or out-of-range target')
        if int(h, 16) > target:
            raise IndexError('insufficient proof of work')

        if block.height == 0:
            if block.prev_hash != '0' * 64:
                raise IndexError('genesis parent must be zero hash')
            if self.db.execute('SELECT 1 FROM block_index LIMIT 1').fetchone():
                raise IndexError('genesis already exists')
            parent_work = 0
            timestamps = []
        else:
            parent = self._row(block.prev_hash)
            if parent is None:
                raise IndexError('unknown parent')
            if block.height != parent[2] + 1:
                raise IndexError('non-contiguous height')
            ancestors = self._ancestor_rows(block.prev_hash, 11)
            timestamps = [r[4] for r in ancestors]
            required = expected_bits(block.height, parent[3], self._all_ancestor_timestamps(block.prev_hash))
            if block.bits != required:
                raise IndexError('unexpected difficulty bits')
            if timestamps and block.timestamp <= sorted(timestamps)[len(timestamps)//2]:
                raise IndexError('timestamp is not greater than median time past')
            parent_work = int(parent[5])

        work = parent_work + block_proof(block.bits, pow_limit=self.pow_limit)
        payload = json.dumps(block.to_obj(), sort_keys=True, separators=(',', ':'))
        try:
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute('INSERT INTO block_index VALUES(?,?,?,?,?,?,?)',
                (h, None if block.height == 0 else block.prev_hash, block.height,
                 block.bits, block.timestamp, str(work), payload))
            tip = self.db.execute("SELECT value FROM index_meta WHERE key='best_tip'").fetchone()
            if tip is None or work > int(self._row(tip[0])[5]):
                self.db.execute("INSERT INTO index_meta(key,value) VALUES('best_tip',?) "
                                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (h,))
            self.db.execute('COMMIT')
        except Exception:
            self.db.execute('ROLLBACK')
            raise
        return {'hash': h, 'parent': None if block.height == 0 else block.prev_hash,
                'height': block.height, 'bits': block.bits, 'timestamp': block.timestamp,
                'chainwork': str(work)}

    def _ancestor_rows(self, block_hash, limit):
        rows=[]; cur=block_hash
        while cur and len(rows)<limit:
            row=self._row(cur)
            if row is None: break
            rows.append(row); cur=row[1]
        return rows

    def _all_ancestor_timestamps(self, block_hash):
        return [r[4] for r in self._ancestor_rows(block_hash, 100000)]

    @staticmethod
    def _record(row):
        return {'hash':row[0], 'parent':row[1], 'height':row[2], 'bits':row[3],
                'timestamp':row[4], 'chainwork':row[5]}

    def best_tip(self):
        row=self.db.execute("SELECT value FROM index_meta WHERE key='best_tip'").fetchone()
        return None if row is None else self._record(self._row(row[0]))

    def get_block(self, block_hash: str):
        row=self._row(block_hash)
        return None if row is None else Block.from_obj(json.loads(row[6]))

    def active_path(self):
        tip=self.best_tip()
        if tip is None: return []
        result=[]; cur=tip['hash']
        while cur:
            row=self._row(cur)
            result.append(row[0]); cur=row[1]
        return list(reversed(result))

    def locator(self, tip_hash: str | None = None):
        if tip_hash is None:
            tip=self.best_tip()
            if tip is None: return []
            tip_hash=tip['hash']
        path=[]; cur=tip_hash
        while cur:
            row=self._row(cur)
            if row is None: raise IndexError('unknown locator tip')
            path.append(row[0]); cur=row[1]
        # Bitcoin-style exponentially increasing steps after the first ten.
        out=[]; step=1; pos=0
        while pos < len(path):
            out.append(path[pos])
            if len(out) > 10: step *= 2
            pos += step
        if path and out[-1] != path[-1]: out.append(path[-1])
        return out

    def find_common(self, locator: list[str]):
        for block_hash in locator:
            row=self._row(block_hash)
            if row is not None: return self._record(row)
        return None

    def blocks_after(self, common_hash: str, *, limit: int = 16):
        if not 1 <= limit <= 128: raise IndexError('invalid block response limit')
        tip=self.best_tip()
        if tip is None: return []
        path=self.active_path()
        try: pos=path.index(common_hash)
        except ValueError: raise IndexError('common block is not on best path')
        return [self.get_block(x) for x in path[pos+1:pos+1+limit]]
