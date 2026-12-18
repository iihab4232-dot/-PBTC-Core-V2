"""PBTC V2 transaction/block state-transition validator (experimental).

This module validates V2 P2PKH spends against an immutable UTXO snapshot and
returns a new snapshot only after the complete block passes. It is not yet
activated in the legacy Chain/P2P runtime and is not a mainnet consensus spec.
"""
from __future__ import annotations
from dataclasses import dataclass
from .consensus import MAX_MONEY, subsidy
from .script_v2 import script_for_address, ScriptV2Error
from .sighash_v2 import verify_input_v2

class TxValidationV2Error(ValueError):
    pass

@dataclass(frozen=True)
class UTXOEntryV2:
    value: int
    script_pubkey: bytes
    height: int
    coinbase: bool = False

@dataclass(frozen=True)
class BlockApplyResultV2:
    utxos: dict
    fees: int
    coinbase_value: int
    txids: tuple[str, ...]


def _money(value, field):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MAX_MONEY:
        raise TxValidationV2Error(f'{field} outside money range')


def _output_script(output):
    try:
        return script_for_address(output.address)
    except (ScriptV2Error, TypeError, ValueError) as exc:
        raise TxValidationV2Error('output address is not a valid PBTC V2 address') from exc


def validate_and_apply_block_v2(transactions, utxo_snapshot, *, height: int,
                                coinbase_maturity: int = 100) -> BlockApplyResultV2:
    """Validate all V2 transactions and return a new UTXO view atomically.

    UTXO keys are ``(txid_v2, vout)`` tuples. Values are UTXOEntryV2 instances
    or mappings with value/script_pubkey/height/coinbase keys. The input mapping
    is never modified, including when validation fails.
    """
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        raise TxValidationV2Error('height must be a positive integer')
    if not isinstance(coinbase_maturity, int) or coinbase_maturity < 0:
        raise TxValidationV2Error('invalid coinbase maturity')
    if not isinstance(transactions, (list, tuple)) or not transactions:
        raise TxValidationV2Error('block must contain a coinbase transaction')
    if not isinstance(utxo_snapshot, dict):
        raise TxValidationV2Error('UTXO snapshot must be a dictionary')

    working = {}
    for key, entry in utxo_snapshot.items():
        if isinstance(entry, UTXOEntryV2):
            working[key] = entry
        elif isinstance(entry, dict):
            try:
                working[key] = UTXOEntryV2(entry['value'], entry['script_pubkey'],
                                           entry['height'], bool(entry.get('coinbase', False)))
            except (KeyError, TypeError) as exc:
                raise TxValidationV2Error('malformed UTXO snapshot entry') from exc
        else:
            raise TxValidationV2Error('unsupported UTXO snapshot entry')

    coinbase = transactions[0]
    if not getattr(coinbase, 'coinbase', False) or coinbase.inputs or not coinbase.outputs:
        raise TxValidationV2Error('first transaction must be the only valid coinbase')
    if getattr(coinbase, 'coinbase_data', None) != str(height):
        raise TxValidationV2Error('coinbase height commitment mismatch')
    if any(getattr(tx, 'coinbase', False) for tx in transactions[1:]):
        raise TxValidationV2Error('multiple coinbase transactions')

    txids = []
    for tx in transactions:
        try:
            txids.append(tx.txid_v2())
        except Exception as exc:
            raise TxValidationV2Error('transaction cannot be encoded as PBTC-TX2') from exc
    if len(set(txids)) != len(txids):
        raise TxValidationV2Error('duplicate transaction id in block')

    fees = 0
    for tx in transactions[1:]:
        if not tx.inputs or not tx.outputs:
            raise TxValidationV2Error('regular transaction requires inputs and outputs')
        seen = set()
        total_in = 0
        resolved = []
        for index, txin in enumerate(tx.inputs):
            outpoint = (txin.txid, txin.vout)
            if outpoint in seen:
                raise TxValidationV2Error('duplicate input in transaction')
            seen.add(outpoint)
            prev = working.get(outpoint)
            if prev is None:
                raise TxValidationV2Error('missing or already-spent V2 UTXO')
            _money(prev.value, 'previous output value')
            if not isinstance(prev.script_pubkey, bytes):
                raise TxValidationV2Error('previous output script must be bytes')
            if not isinstance(prev.height, int) or prev.height < 0 or prev.height > height:
                raise TxValidationV2Error('invalid previous output height')
            if prev.coinbase and height - prev.height < coinbase_maturity:
                raise TxValidationV2Error('coinbase output is immature')
            if not verify_input_v2(tx, index, prev.value, prev.script_pubkey):
                raise TxValidationV2Error('V2 signature or P2PKH ownership check failed')
            total_in += prev.value
            if total_in > MAX_MONEY:
                raise TxValidationV2Error('input total exceeds money range')
            resolved.append(outpoint)

        total_out = 0
        scripts = []
        for output in tx.outputs:
            _money(output.value, 'output value')
            scripts.append(_output_script(output))
            total_out += output.value
            if total_out > MAX_MONEY:
                raise TxValidationV2Error('output total exceeds money range')
        if total_out > total_in:
            raise TxValidationV2Error('outputs exceed inputs')
        fee = total_in - total_out
        fees += fee
        if fees > MAX_MONEY:
            raise TxValidationV2Error('block fees exceed money range')

        # Mutate only the private working copy after the entire tx is valid.
        for outpoint in resolved:
            del working[outpoint]
        txid = tx.txid_v2()
        for index, (output, script) in enumerate(zip(tx.outputs, scripts)):
            outpoint = (txid, index)
            if outpoint in working:
                raise TxValidationV2Error('V2 outpoint collision')
            working[outpoint] = UTXOEntryV2(output.value, script, height, False)

    cb_total = 0
    cb_scripts = []
    for output in coinbase.outputs:
        _money(output.value, 'coinbase output value')
        cb_scripts.append(_output_script(output))
        cb_total += output.value
        if cb_total > MAX_MONEY:
            raise TxValidationV2Error('coinbase total exceeds money range')
    if cb_total > subsidy(height) + fees:
        raise TxValidationV2Error('coinbase exceeds subsidy plus transaction fees')
    cbid = txids[0]
    for index, (output, script) in enumerate(zip(coinbase.outputs, cb_scripts)):
        outpoint = (cbid, index)
        if outpoint in working:
            raise TxValidationV2Error('coinbase outpoint collision')
        working[outpoint] = UTXOEntryV2(output.value, script, height, True)

    return BlockApplyResultV2(utxos=working, fees=fees,
                              coinbase_value=cb_total, txids=tuple(txids))
