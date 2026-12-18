import tempfile
import unittest

from pbtc.mining import open_coordinator
from pbtc.p2p_v2 import P2PConfig, P2PNode, ProtocolError, request, sync_from_peer, sync_headers_first
from pbtc.crypto import new_private_key, public_key_bytes, address_from_pubkey


class P2PV2Tests(unittest.TestCase):
    def test_sync_appends_blocks_and_rebuilds_remote_utxo(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            source = open_coordinator(a, coinbase_maturity=0)
            receiver = open_coordinator(b, coinbase_maturity=0)
            key = new_private_key()
            address = address_from_pubkey(public_key_bytes(key))
            source.mine(address)
            source.mine(address)

            node = P2PNode(source, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                self.assertEqual(sync_from_peer(receiver, (host, port)), 2)
                self.assertEqual(receiver.chain.height, 2)
                self.assertEqual(len(receiver.state.all()), 2)
                self.assertEqual(receiver.chain.blocks[-1].hash(), source.chain.blocks[-1].hash())
            finally:
                node.stop()
                source.state.close()
                receiver.state.close()


    def test_headers_first_sync_downloads_matching_blocks(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            source = open_coordinator(a, coinbase_maturity=0)
            receiver = open_coordinator(b, coinbase_maturity=0)
            key = new_private_key()
            address = address_from_pubkey(public_key_bytes(key))
            source.mine(address)
            source.mine(address)
            node = P2PNode(source, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                self.assertEqual(sync_headers_first(receiver, (host, port)), 2)
                self.assertEqual(receiver.chain.height, 2)
                self.assertEqual(receiver.chain.blocks[-1].hash(), source.chain.blocks[-1].hash())
                self.assertEqual(len(receiver.state.all()), 2)
            finally:
                node.stop()
                source.state.close()
                receiver.state.close()


    def test_headers_first_reorganizes_to_greater_work_peer_branch(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            source = open_coordinator(a, coinbase_maturity=0)
            receiver = open_coordinator(b, coinbase_maturity=0)
            key_a = new_private_key()
            key_b = new_private_key()
            address_a = address_from_pubkey(public_key_bytes(key_a))
            address_b = address_from_pubkey(public_key_bytes(key_b))
            receiver.mine(address_a)
            source.mine(address_b)
            source.mine(address_b)
            node = P2PNode(source, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                self.assertEqual(sync_headers_first(receiver, (host, port)), 1)
                self.assertEqual(receiver.chain.height, 2)
                self.assertEqual(receiver.chain.blocks[-1].hash(), source.chain.blocks[-1].hash())
                self.assertEqual(len(receiver.state.all()), 2)
                self.assertTrue(all(item['address'] == address_b for item in receiver.state.all().values()))
            finally:
                node.stop()
                source.state.close()
                receiver.state.close()

    def test_headers_first_rejects_malformed_locator(self):
        with tempfile.TemporaryDirectory() as d:
            coordinator = open_coordinator(d, coinbase_maturity=0)
            node = P2PNode(coordinator, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                with self.assertRaises(ProtocolError):
                    request((host, port), 'get_headers', locator='not-a-list')
            finally:
                node.stop()
                coordinator.state.close()

    def test_network_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            coordinator = open_coordinator(d, coinbase_maturity=0)
            node = P2PNode(coordinator, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                with self.assertRaises(ProtocolError):
                    request((host, port), 'hello', network='WRONG-NETWORK')
            finally:
                node.stop()
                coordinator.state.close()

    def test_peer_cannot_skip_height(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            source = open_coordinator(a, coinbase_maturity=0)
            receiver = open_coordinator(b, coinbase_maturity=0)
            node = P2PNode(source, P2PConfig('127.0.0.1', 0))
            host, port = node.start()
            try:
                self.assertEqual(sync_from_peer(receiver, (host, port)), 0)
                self.assertEqual(receiver.chain.height, 0)
            finally:
                node.stop()
                source.state.close()
                receiver.state.close()


if __name__ == '__main__':
    unittest.main()
