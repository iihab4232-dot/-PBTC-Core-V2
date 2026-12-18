import json
import tempfile
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

import pytest

from pbtc.v2_rpc import dispatch, make_handler, _is_loopback, V2RPCError
from pbtc.v2_state_db import V2StateDB


def test_loopback_binding_policy():
    assert _is_loopback('127.0.0.1')
    assert _is_loopback('::1')
    assert _is_loopback('localhost')
    assert not _is_loopback('0.0.0.0')
    assert not _is_loopback('192.0.2.1')


def test_empty_state_rpc_methods(tmp_path):
    db = V2StateDB(tmp_path / 'v2_state.sqlite')
    assert dispatch(db, 'getblockcount', []) == 0
    assert dispatch(db, 'getbestblockhash', []) == '00' * 32
    assert dispatch(db, 'getutxocount', []) == 0
    assert dispatch(db, 'getchaintip', [])['chainwork'] == '0'
    assert dispatch(db, 'auditstate', [])['ok'] is True


def test_unknown_method_rejected(tmp_path):
    db = V2StateDB(tmp_path / 'v2_state.sqlite')
    with pytest.raises(V2RPCError) as exc:
        dispatch(db, 'sendrawtransaction', [])
    assert exc.value.code == -32601


def test_mutating_methods_not_exposed(tmp_path):
    db = V2StateDB(tmp_path / 'v2_state.sqlite')
    for method in ('submitblock', 'sendrawtransaction', 'stop', 'generatetoaddress'):
        with pytest.raises(V2RPCError):
            dispatch(db, method, [])


def test_parameter_validation(tmp_path):
    db = V2StateDB(tmp_path / 'v2_state.sqlite')
    with pytest.raises(V2RPCError):
        dispatch(db, 'getblockcount', ['extra'])
    with pytest.raises(V2RPCError):
        dispatch(db, 'getblockhash', [True])
    with pytest.raises(V2RPCError):
        dispatch(db, 'gettxout', ['not-a-txid', 0])


def test_missing_block_is_error(tmp_path):
    db = V2StateDB(tmp_path / 'v2_state.sqlite')
    with pytest.raises(V2RPCError) as exc:
        dispatch(db, 'getblockhash', [1])
    assert exc.value.code == -8


def test_http_json_rpc_read_only(tmp_path):
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/'
        body = json.dumps({'jsonrpc': '2.0', 'id': 7, 'method': 'getblockcount', 'params': []}).encode()
        req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=3) as response:
            payload = json.loads(response.read())
        assert payload == {'jsonrpc': '2.0', 'id': 7, 'result': 0}

        bad = json.dumps({'jsonrpc': '2.0', 'id': 8, 'method': 'sendrawtransaction', 'params': []}).encode()
        req = urllib.request.Request(url, data=bad, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=3) as response:
            payload = json.loads(response.read())
        assert payload['error']['code'] == -32601
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_http_rejects_get(tmp_path):
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/', timeout=3)
        assert exc.value.code == 405
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=3)
