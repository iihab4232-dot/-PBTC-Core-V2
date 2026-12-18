import argparse, json
from .chain import Chain
from .wallet import create_wallet, load_wallet
from .rpc import serve
from .p2p import serve_node

def main():
    p=argparse.ArgumentParser(prog='pbtc'); sub=p.add_subparsers(dest='cmd',required=True)
    for name in ('init','info','verify'):
        q=sub.add_parser(name); q.add_argument('--datadir',default='./data')
    q=sub.add_parser('wallet-new'); q.add_argument('--wallet',default='./wallet.json')
    q=sub.add_parser('mine'); q.add_argument('--datadir',default='./data'); q.add_argument('--address',required=True); q.add_argument('--blocks',type=int,default=1)
    q=sub.add_parser('rpc'); q.add_argument('--datadir',default='./data'); q.add_argument('--host',default='127.0.0.1'); q.add_argument('--port',type=int,default=18443)
    q=sub.add_parser('node'); q.add_argument('--datadir',default='./data'); q.add_argument('--host',default='127.0.0.1'); q.add_argument('--port',type=int,default=18444); q.add_argument('--peer',action='append',default=[])
    q=sub.add_parser('node-v2'); q.add_argument('--datadir',default='./data'); q.add_argument('--host',default='127.0.0.1'); q.add_argument('--port',type=int,default=18445); q.add_argument('--peer',action='append',default=[]); q.add_argument('--coinbase-maturity',type=int,default=100)
    for name in ('v2-info','v2-audit'):
        q=sub.add_parser(name); q.add_argument('--datadir',default='./data')
    q=sub.add_parser('v2-rpc'); q.add_argument('--datadir',default='./data'); q.add_argument('--host',default='127.0.0.1'); q.add_argument('--port',type=int,default=18446)
    q=sub.add_parser('v2-mine-testnet'); q.add_argument('--datadir',default='./pbtc-v2-data'); q.add_argument('--address',required=True); q.add_argument('--expected-bits',required=True,type=lambda x:int(x,0)); q.add_argument('--median-time-past',required=True,type=int); q.add_argument('--timestamp',type=int); q.add_argument('--max-nonce',type=int,default=5000000); q.add_argument('--coinbase-maturity',type=int,default=100); q.add_argument('--tx-file',help='JSON array of ordinary PBTC-TX2 transaction objects (testnet only)')
    q=sub.add_parser('v2-node-testnet'); q.add_argument('--datadir',default='./pbtc-v2-data'); q.add_argument('--host',default='127.0.0.1'); q.add_argument('--port',type=int,default=18447); q.add_argument('--peer',action='append',default=[]); q.add_argument('--expected-bits',required=True,type=lambda x:int(x,0)); q.add_argument('--coinbase-maturity',type=int,default=100)
    a=p.parse_args()
    if a.cmd=='wallet-new': print(json.dumps(create_wallet(a.wallet),indent=2))
    elif a.cmd=='rpc': serve(a.datadir,a.host,a.port)
    elif a.cmd=='node': serve_node(a.datadir,a.host,a.port,a.peer)
    elif a.cmd in ('v2-info','v2-audit'):
        from pathlib import Path
        from .v2_state_db import V2StateDB
        db=V2StateDB(Path(a.datadir)/'v2_state.sqlite')
        print(json.dumps(db.tip() if a.cmd=='v2-info' else db.audit(),indent=2))
    elif a.cmd=='v2-rpc':
        from .v2_rpc import serve_v2_rpc
        serve_v2_rpc(a.datadir,a.host,a.port)
    elif a.cmd=='v2-node-testnet':
        import time
        from pathlib import Path
        from .v2_state_db import V2StateDB
        from .p2p_state_v2 import P2PStateConfig, P2PStateNode, sync_v2_from_peer
        db=V2StateDB(Path(a.datadir)/'v2_state.sqlite')
        for peer in a.peer:
            host,port=peer.rsplit(':',1)
            try: print('Synced V2 blocks:',sync_v2_from_peer(db,(host,int(port)),expected_bits=a.expected_bits,coinbase_maturity=a.coinbase_maturity))
            except Exception as exc: print(f'Peer {peer} sync failed: {exc}')
        node=P2PStateNode(db,P2PStateConfig(a.host,a.port,expected_bits=a.expected_bits,coinbase_maturity=a.coinbase_maturity))
        print('PBTC V2 testnet P2P listening on',node.start())
        try:
            while True: time.sleep(3600)
        except KeyboardInterrupt: node.stop()
    elif a.cmd=='v2-mine-testnet':
        from pathlib import Path
        from .v2_state_db import V2StateDB
        from .v2_mining import mine_coinbase_block
        db=V2StateDB(Path(a.datadir)/'v2_state.sqlite')
        mempool=None
        if a.tx_file:
            from .v2_mempool import V2Mempool
            from .transaction import Transaction
            with open(a.tx_file, encoding='utf-8') as f:
                tx_objects=json.load(f)
            if not isinstance(tx_objects,list):
                raise SystemExit('--tx-file must contain a JSON array')
            mempool=V2Mempool(db,a.address,coinbase_maturity=a.coinbase_maturity)
            for obj in tx_objects:
                mempool.submit(Transaction.from_obj(obj))
        result=mine_coinbase_block(db,a.address,expected_bits=a.expected_bits,median_time_past=a.median_time_past,timestamp=a.timestamp,max_nonce=a.max_nonce,coinbase_maturity=a.coinbase_maturity,mempool=mempool)
        print(json.dumps(result,indent=2))
    elif a.cmd=='node-v2':
        import time
        from .mining import open_coordinator
        from .p2p_v2 import P2PConfig, P2PNode, sync_headers_first
        coordinator=open_coordinator(a.datadir, coinbase_maturity=a.coinbase_maturity)
        for peer in a.peer:
            host,port=peer.rsplit(':',1)
            try: print('Synced blocks:',sync_headers_first(coordinator,(host,int(port))))
            except Exception as exc: print(f'Peer {peer} sync failed: {exc}')
        node=P2PNode(coordinator,P2PConfig(a.host,a.port)); print('PBTC P2P v2 headers-first testnet listening on',node.start())
        try:
            while True: time.sleep(3600)
        except KeyboardInterrupt: node.stop()
    else:
        c=Chain(a.datadir)
        if a.cmd=='init': print('Initialized',json.dumps(c.info()))
        elif a.cmd=='info': print(json.dumps(c.info(),indent=2))
        elif a.cmd=='verify': print('OK' if c.verify() else 'INVALID')
        elif a.cmd=='mine':
            for _ in range(a.blocks): print('Mined',c.mine_block(a.address).hash())
if __name__=='__main__': main()
