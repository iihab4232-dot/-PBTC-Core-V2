import pytest

from pbtc.consensus import GENESIS_BITS
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import encode_p2pkh_address
from pbtc.v2_mining import mine_coinbase_block
from pbtc.v2_state_db import V2StateDB
from pbtc.p2p_state_v2 import (
    P2PStateConfig, P2PStateNode, P2PStateError, request, sync_v2_from_peer,
)


def address():
    return encode_p2pkh_address(public_key_bytes(new_private_key()))


def test_v2_peer_syncs_real_v2_blocks_and_utxo_state(tmp_path):
    source = V2StateDB(tmp_path / 'source.sqlite')
    receiver = V2StateDB(tmp_path / 'receiver.sqlite')
    addr = address()
    mine_coinbase_block(source, addr, expected_bits=GENESIS_BITS,
                        median_time_past=0, timestamp=1000, now=1000)
    mine_coinbase_block(source, addr, expected_bits=GENESIS_BITS,
                        median_time_past=1000, timestamp=1600, now=1600)
    node = P2PStateNode(source, P2PStateConfig('127.0.0.1', 0, expected_bits=GENESIS_BITS))
    host, port = node.start()
    try:
        assert sync_v2_from_peer(receiver, (host, port), expected_bits=GENESIS_BITS) == 2
        assert receiver.tip()['height'] == 2
        assert receiver.tip()['hash'] == source.tip()['hash']
        assert receiver.utxo_count() == source.utxo_count() == 2
        assert receiver.audit()['ok']
    finally:
        node.stop()


def test_v2_peer_rejects_wrong_network(tmp_path):
    db = V2StateDB(tmp_path / 'state.sqlite')
    node = P2PStateNode(db, P2PStateConfig('127.0.0.1', 0, expected_bits=GENESIS_BITS))
    host, port = node.start()
    try:
        with pytest.raises(P2PStateError, match='network or protocol'):
            request((host, port), 'hello', network='WRONG')
    finally:
        node.stop()


def test_v2_sync_rejects_peer_difficulty_mismatch(tmp_path):
    source = V2StateDB(tmp_path / 'source.sqlite')
    receiver = V2StateDB(tmp_path / 'receiver.sqlite')
    mine_coinbase_block(source, address(), expected_bits=GENESIS_BITS,
                        median_time_past=0, timestamp=1000, now=1000)
    node = P2PStateNode(source, P2PStateConfig('127.0.0.1', 0, expected_bits=GENESIS_BITS))
    host, port = node.start()
    try:
        with pytest.raises(ValueError, match='difficulty'):
            sync_v2_from_peer(receiver, (host, port), expected_bits=0x1f00ffff)
        assert receiver.tip()['height'] == 0
    finally:
        node.stop()


def test_v2_peer_status_reports_database_audit(tmp_path):
    db = V2StateDB(tmp_path / 'state.sqlite')
    node = P2PStateNode(db, P2PStateConfig('127.0.0.1', 0, expected_bits=GENESIS_BITS))
    host, port = node.start()
    try:
        result = request((host, port), 'status')
        assert result['ok'] is True
        assert result['sqlite_integrity'] == 'ok'
        assert result['height'] == 0
    finally:
        node.stop()
