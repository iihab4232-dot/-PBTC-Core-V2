import pytest

from pbtc.consensus import GENESIS_BITS, subsidy
from pbtc.crypto import new_private_key, public_key_bytes
from pbtc.script_v2 import encode_p2pkh_address, script_for_address
from pbtc.sighash_v2 import sign_input_v2
from pbtc.transaction import Transaction, TxInput, TxOutput
from pbtc.v2_mempool import V2Mempool, V2MempoolError
from pbtc.v2_mining import mine_coinbase_block
from pbtc.v2_state_db import V2StateDB


def addr(key=None):
    return encode_p2pkh_address(public_key_bytes(key or new_private_key()))


def test_mempool_submit_prevents_double_spend_and_mines_fees(tmp_path):
    db = V2StateDB(tmp_path / 'state.sqlite')
    owner = new_private_key()
    owner_addr = addr(owner)
    receiver = addr()
    first = mine_coinbase_block(db, owner_addr, expected_bits=GENESIS_BITS,
                                median_time_past=0, timestamp=1000, now=1000,
                                coinbase_maturity=0)
    coinbase_txid = db.get_block_hash(1)  # block hash is not the txid; read block below
    from pbtc.consensus_v2 import BlockV2
    block = BlockV2.deserialize(db.get_block(1))
    prev_txid = block.transactions[0].txid_v2()
    prev_value = subsidy(1)
    script = script_for_address(owner_addr)

    def spend(value_out):
        tx = Transaction([TxInput(prev_txid, 0)], [TxOutput(value_out, receiver)])
        sign_input_v2(tx, 0, owner, prev_value, script)
        return tx

    pool = V2Mempool(db, owner_addr, coinbase_maturity=0)
    tx = spend(prev_value - 321)
    accepted = pool.submit(tx)
    assert accepted['fee'] == 321
    assert len(pool) == 1
    with pytest.raises(V2MempoolError, match='double spend'):
        pool.submit(spend(prev_value - 100))

    mined = mine_coinbase_block(db, owner_addr, expected_bits=GENESIS_BITS,
                                median_time_past=1000, timestamp=1600, now=1600,
                                coinbase_maturity=0, mempool=pool)
    assert mined['fees_collected'] == 321
    assert mined['tx_count'] == 2
    assert len(pool) == 0
    block2 = BlockV2.deserialize(db.get_block(2))
    assert block2.transactions[0].outputs[0].value == subsidy(2) + 321
    assert block2.transactions[1].txid_v2() == tx.txid_v2()
    assert db.audit()['ok']


def test_mempool_rejects_invalid_signature(tmp_path):
    db = V2StateDB(tmp_path / 'state.sqlite')
    key = new_private_key()
    owner = addr(key)
    mine_coinbase_block(db, owner, expected_bits=GENESIS_BITS,
                        median_time_past=0, timestamp=1000, now=1000,
                        coinbase_maturity=0)
    from pbtc.consensus_v2 import BlockV2
    prev = BlockV2.deserialize(db.get_block(1)).transactions[0]
    tx = Transaction([TxInput(prev.txid_v2(), 0)], [TxOutput(subsidy(1)-10, addr())])
    # No valid signature is attached.
    pool = V2Mempool(db, owner, coinbase_maturity=0)
    with pytest.raises(V2MempoolError, match='signature'):
        pool.submit(tx)
    assert len(pool) == 0


def test_mempool_rejects_unconfirmed_parent_dependency(tmp_path):
    db = V2StateDB(tmp_path / 'state.sqlite')
    key = new_private_key()
    owner = addr(key)
    receiver = addr()
    mine_coinbase_block(db, owner, expected_bits=GENESIS_BITS,
                        median_time_past=0, timestamp=1000, now=1000,
                        coinbase_maturity=0)
    from pbtc.consensus_v2 import BlockV2
    parent = BlockV2.deserialize(db.get_block(1)).transactions[0]
    parent_tx = Transaction([TxInput(parent.txid_v2(), 0)], [TxOutput(subsidy(1)-100, receiver)])
    sign_input_v2(parent_tx, 0, key, subsidy(1), script_for_address(owner))
    pool = V2Mempool(db, owner, coinbase_maturity=0)
    pool.submit(parent_tx)
    child = Transaction([TxInput(parent_tx.txid_v2(), 0)], [TxOutput(subsidy(1)-200, owner)])
    # Child refers to an unconfirmed output, which is intentionally unsupported.
    with pytest.raises(V2MempoolError, match='missing or already-spent'):
        pool.submit(child)
