import pytest

from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import encode_p2pkh_address
from pbtc.v2_mining import mine_coinbase_block, V2MiningError
from pbtc.v2_state_db import V2StateDB


def address():
    return encode_p2pkh_address(public_key_bytes(new_private_key()))


def test_mines_and_commits_v2_coinbase_block(tmp_path):
    db = V2StateDB(tmp_path / 'v2.sqlite')
    addr = address()
    result = mine_coinbase_block(db, addr, expected_bits=GENESIS_BITS,
                                 median_time_past=0, timestamp=1000, now=1000)
    assert result['height'] == 1
    assert result['fees_collected'] == 0
    assert result['mode'] == 'coinbase-only-testnet'
    assert db.tip()['hash'] == result['hash']
    assert db.utxo_count() == 1
    assert db.audit()['ok']


def test_mines_next_block_extending_previous_tip(tmp_path):
    db = V2StateDB(tmp_path / 'v2.sqlite')
    addr = address()
    first = mine_coinbase_block(db, addr, expected_bits=GENESIS_BITS,
                                median_time_past=0, timestamp=1000, now=1000)
    second = mine_coinbase_block(db, addr, expected_bits=GENESIS_BITS,
                                 median_time_past=1000, timestamp=1600, now=1600)
    assert second['height'] == 2
    assert second['hash'] != first['hash']
    assert db.tip()['height'] == 2
    assert db.utxo_count() == 2


def test_invalid_address_does_not_advance_state(tmp_path):
    db = V2StateDB(tmp_path / 'v2.sqlite')
    with pytest.raises(ValueError):
        mine_coinbase_block(db, 'not-a-pbtc-address', expected_bits=GENESIS_BITS,
                            median_time_past=0, timestamp=1000, now=1000)
    assert db.tip()['height'] == 0
    assert db.utxo_count() == 0


def test_timestamp_must_exceed_mtp(tmp_path):
    db = V2StateDB(tmp_path / 'v2.sqlite')
    with pytest.raises(V2MiningError, match='Median Time Past'):
        mine_coinbase_block(db, address(), expected_bits=GENESIS_BITS,
                            median_time_past=1000, timestamp=1000, now=1000)
    assert db.tip()['height'] == 0


def test_nonce_exhaustion_does_not_commit(tmp_path):
    db = V2StateDB(tmp_path / 'v2.sqlite')
    # An impossibly hard but canonical compact target within range makes the
    # one-nonce test deterministically fail without changing chain state.
    with pytest.raises((ValueError, RuntimeError)):
        mine_coinbase_block(db, address(), expected_bits=0x03000001,
                            median_time_past=0, timestamp=1000, now=1000,
                            max_nonce=1)
    assert db.tip()['height'] == 0
    assert db.utxo_count() == 0
