from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import urllib.request,urllib.error
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  try:
   req=urllib.request.Request('http://127.0.0.1:28080'+self.path,headers={k:v for k,v in self.headers.items() if k.lower() in ['range','accept']})
   with urllib.request.urlopen(req,timeout=45) as r:data=r.read();typ=r.headers.get('Content-Type','');code=r.status;headers=r.headers
   if 'json' in typ:data=data.replace(b'http://127.0.0.1:28080',b'http://127.0.0.1:8098').replace(b'http://10.0.2.15:8080',b'http://127.0.0.1:8098')
   self.send_response(code)
   for name in ['Content-Type','Content-Range','Accept-Ranges']:
    if name in headers:self.send_header(name,headers[name])
   self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
   self.send_header('Content-Security-Policy',"default-src 'self' blob: data:; connect-src 'self' blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; worker-src 'self' blob:; font-src 'self' data:")
   self.end_headers();self.wfile.write(data)
  except (BrokenPipeError,ConnectionResetError):pass
  except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError) as e:self.send_error(getattr(e,'code',502))
 def log_message(self,*args):pass
ThreadingHTTPServer(('127.0.0.1',8098),Handler).serve_forever()
