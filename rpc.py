import base64, json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from .chain import Chain

def serve(datadir, host='127.0.0.1', port=18443):
    token=os.environ.get('PBTC_RPC_TOKEN')
    if not token: raise RuntimeError('Set PBTC_RPC_TOKEN before starting RPC')
    chain=Chain(datadir)
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            expected='Basic '+base64.b64encode(('pbtc:'+token).encode()).decode()
            if self.headers.get('Authorization')!=expected:
                self.send_response(401); self.end_headers(); return
            try:
                req=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
                method=req.get('method'); params=req.get('params',[])
                if method=='getinfo': result=chain.info()
                elif method=='getblockcount': result=chain.height
                elif method=='getblockhash': result=chain.blocks[int(params[0])].hash()
                elif method=='getutxos': result=chain.utxos()
                elif method=='verifychain': result=chain.verify()
                else: raise ValueError('method not found')
                out={'jsonrpc':'2.0','id':req.get('id'),'result':result,'error':None}; code=200
            except Exception as e:
                out={'jsonrpc':'2.0','id':None,'result':None,'error':{'message':str(e)}}; code=400
            raw=json.dumps(out).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def log_message(self,*args): pass
    HTTPServer((host,port),Handler).serve_forever()
