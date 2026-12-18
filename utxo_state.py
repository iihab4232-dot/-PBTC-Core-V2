"""Transactional SQLite UTXO state engine for PBTC engineering testnet.

This module is a reference implementation, not a frozen mainnet consensus spec.
"""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from .consensus import MAX_MONEY, subsidy
from .crypto import address_from_pubkey

class UTXOError(ValueError):
    pass

class UTXOState:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS utxos(
          txid TEXT NOT NULL, vout INTEGER NOT NULL, value INTEGER NOT NULL,
          address TEXT NOT NULL, height INTEGER NOT NULL, coinbase INTEGER NOT NULL,
          PRIMARY KEY(txid,vout));
        CREATE TABLE IF NOT EXISTS undo(
          block_hash TEXT NOT NULL, seq INTEGER NOT NULL, action TEXT NOT NULL,
          txid TEXT NOT NULL, vout INTEGER NOT NULL, value INTEGER,
          address TEXT, height INTEGER, coinbase INTEGER,
          PRIMARY KEY(block_hash,seq));
        CREATE TABLE IF NOT EXISTS applied_blocks(
          block_hash TEXT PRIMARY KEY, height INTEGER NOT NULL UNIQUE);
        ''')

    def close(self):
        self.db.close()

    def get(self, txid: str, vout: int):
        row = self.db.execute('SELECT value,address,height,coinbase FROM utxos WHERE txid=? AND vout=?', (txid,vout)).fetchone()
        return None if row is None else {'value':row[0], 'address':row[1], 'height':row[2], 'coinbase':bool(row[3])}

    def all(self):
        rows=self.db.execute('SELECT txid,vout,value,address,height,coinbase FROM utxos ORDER BY txid,vout').fetchall()
        return {f'{r[0]}:{r[1]}': {'value':r[2],'address':r[3],'height':r[4],'coinbase':bool(r[5])} for r in rows}

    def connect_block(self, block, *, coinbase_maturity: int = 100):
        """Validate and atomically apply one non-genesis block; rollback on any error."""
        if block.height <= 0 or not block.transactions:
            raise UTXOError('expected a non-genesis block with transactions')
        if not block.transactions[0].coinbase or any(t.coinbase for t in block.transactions[1:]):
            raise UTXOError('block must contain exactly one first-position coinbase')
        block_hash=block.hash()
        if self.db.execute('SELECT 1 FROM applied_blocks WHERE block_hash=?',(block_hash,)).fetchone():
            raise UTXOError('block already applied')
        seq=0
        try:
            self.db.execute('BEGIN IMMEDIATE')
            fees=0
            for tx in block.transactions[1:]:
                if tx.coinbase or not tx.inputs or not tx.outputs:
                    raise UTXOError('invalid regular transaction structure')
                txid=tx.txid()
                seen=set()
                total_in=0
                for n, inp in enumerate(tx.inputs):
                    key=(inp.txid,inp.vout)
                    if key in seen:
                        raise UTXOError('duplicate input in transaction')
                    seen.add(key)
                    row=self.db.execute('SELECT value,address,height,coinbase FROM utxos WHERE txid=? AND vout=?',key).fetchone()
                    if row is None:
                        raise UTXOError('missing or already-spent UTXO')
                    value,address,created_height,is_coinbase=row
                    if is_coinbase and block.height-created_height < coinbase_maturity:
                        raise UTXOError('coinbase output is immature')
                    try:
                        pub=bytes.fromhex(inp.pubkey)
                    except (ValueError,TypeError):
                        raise UTXOError('invalid public key encoding')
                    if address_from_pubkey(pub) != address or not tx.verify_input(n):
                        raise UTXOError('input ownership or signature verification failed')
                    total_in += value
                    self.db.execute('DELETE FROM utxos WHERE txid=? AND vout=?',key)
                    self.db.execute('INSERT INTO undo VALUES(?,?,?,?,?,?,?,?,?)',
                        (block_hash,seq,'restore',inp.txid,inp.vout,value,address,created_height,is_coinbase))
                    seq+=1
                total_out=sum(o.value for o in tx.outputs)
                if any(not isinstance(o.value,int) or o.value < 0 or o.value > MAX_MONEY for o in tx.outputs):
                    raise UTXOError('output value outside money range')
                if total_out > total_in or total_out > MAX_MONEY:
                    raise UTXOError('outputs exceed inputs or money range')
                fees += total_in-total_out
                for n,out in enumerate(tx.outputs):
                    if not isinstance(out.address,str) or not out.address:
                        raise UTXOError('empty output address')
                    self._insert_output(block_hash,seq,txid,n,out.value,out.address,block.height,False)
                    seq+=1
            cb=block.transactions[0]
            if cb.inputs or not cb.outputs:
                raise UTXOError('coinbase must have no inputs and at least one output')
            if cb.coinbase_data != str(block.height):
                raise UTXOError('coinbase height commitment mismatch')
            cb_total=sum(o.value for o in cb.outputs)
            if any(not isinstance(o.value,int) or o.value < 0 or o.value > MAX_MONEY for o in cb.outputs):
                raise UTXOError('coinbase output outside money range')
            if cb_total > subsidy(block.height)+fees:
                raise UTXOError('coinbase pays more than subsidy plus fees')
            cbid=cb.txid()
            for n,out in enumerate(cb.outputs):
                if not isinstance(out.address,str) or not out.address:
                    raise UTXOError('empty coinbase address')
                self._insert_output(block_hash,seq,cbid,n,out.value,out.address,block.height,True)
                seq+=1
            self.db.execute('INSERT INTO applied_blocks(block_hash,height) VALUES(?,?)',(block_hash,block.height))
            self.db.execute('COMMIT')
        except Exception:
            self.db.execute('ROLLBACK')
            raise

    def _insert_output(self, block_hash, seq, txid, vout, value, address, height, coinbase):
        existing=self.db.execute('SELECT 1 FROM utxos WHERE txid=? AND vout=?',(txid,vout)).fetchone()
        if existing:
            raise UTXOError('outpoint collision with an unspent output')
        self.db.execute('INSERT INTO utxos VALUES(?,?,?,?,?,?)',(txid,vout,value,address,height,int(coinbase)))
        self.db.execute('INSERT INTO undo VALUES(?,?,?,?,?,?,?,?,?)',
            (block_hash,seq,'delete',txid,vout,None,None,None,None))

    def disconnect_tip(self, block_hash: str):
        """Undo one applied tip block. Caller must enforce active-chain tip ordering."""
        row=self.db.execute('SELECT height FROM applied_blocks WHERE block_hash=?',(block_hash,)).fetchone()
        if row is None:
            raise UTXOError('block is not applied')
        try:
            self.db.execute('BEGIN IMMEDIATE')
            actions=self.db.execute('SELECT action,txid,vout,value,address,height,coinbase FROM undo WHERE block_hash=? ORDER BY seq DESC',(block_hash,)).fetchall()
            for action,txid,vout,value,address,height,coinbase in actions:
                if action=='delete':
                    self.db.execute('DELETE FROM utxos WHERE txid=? AND vout=?',(txid,vout))
                elif action=='restore':
                    self.db.execute('INSERT INTO utxos VALUES(?,?,?,?,?,?)',(txid,vout,value,address,height,coinbase))
                else:
                    raise UTXOError('unknown undo action')
            self.db.execute('DELETE FROM undo WHERE block_hash=?',(block_hash,))
            self.db.execute('DELETE FROM applied_blocks WHERE block_hash=?',(block_hash,))
            self.db.execute('COMMIT')
        except Exception:
            self.db.execute('ROLLBACK')
            raise
