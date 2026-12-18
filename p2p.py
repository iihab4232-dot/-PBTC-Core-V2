import json, socket, threading
from .chain import Chain

def _send(sock, obj):
    data=json.dumps(obj,separators=(',',':')).encode()+b'\n'; sock.sendall(data)

def _recv(file):
    line=file.readline(8_000_001)
    if not line or len(line)>8_000_000: raise ConnectionError('invalid P2P frame')
    return json.loads(line)

def serve_node(datadir, host='127.0.0.1', port=18444, peers=None):
    chain=Chain(datadir); peers=peers or []
    def handle(conn):
        with conn:
            f=conn.makefile('rb')
            try:
                while True:
                    req=_recv(f); cmd=req.get('cmd')
                    if cmd=='hello': _send(conn,{'ok':True,'info':chain.info()})
                    elif cmd=='getblocks': _send(conn,{'blocks':[b.to_obj() for b in chain.blocks]})
                    elif cmd=='submitblock':
                        from .block import Block
                        b=Block.from_obj(req['block']); chain.add_block(b); _send(conn,{'ok':True})
                    elif cmd=='ping': _send(conn,{'pong':req.get('nonce')})
                    else: _send(conn,{'error':'unknown command'})
            except Exception: return
    server=socket.socket(); server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); server.bind((host,port)); server.listen()
    def accept_loop():
        while True:
            c,_=server.accept(); threading.Thread(target=handle,args=(c,),daemon=True).start()
    threading.Thread(target=accept_loop,daemon=True).start()
    for peer in peers:
        h,p=peer.rsplit(':',1)
        try:
            with socket.create_connection((h,int(p)),timeout=3) as s:
                f=s.makefile('rb'); _send(s,{'cmd':'getblocks'}); response=_recv(f)
                for item in response.get('blocks',[])[len(chain.blocks):]:
                    from .block import Block
                    chain.add_block(Block.from_obj(item))
        except Exception as e: print(f'peer {peer}: {e}')
    print(f'PBTC P2P listening on {host}:{port}; Ctrl+C to stop')
    try:
        while True: threading.Event().wait(3600)
    except KeyboardInterrupt: server.close()
