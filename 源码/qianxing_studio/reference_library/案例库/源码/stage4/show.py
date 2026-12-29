"""仅供本机聊天侧栏预览。只读、无目录列表、无项目 API，用户双击离线页不需此进程。"""
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,unquote
from hashlib import sha256
import time
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4.safe import OUT,check_path,write_new


def inventory():
    return ('小店/临水茶铺.html','小店/同角度对照.html','小店/场地实查.html','汽车/关窗与减件.html',
            *('小店/固定机位/'+t+'/'+s+'.png' for t in ('白天','灯下','沿途') for s in (
                ('栈道来路','茶招贴近','临水侧','背面','通道俯视') if t=='沿途'
                else ('全貌','正门','进店','窗边看水','室内回望'))))


def build_home(path):
    import json
    root=json.dumps(str(OUT)+'\\',ensure_ascii=False)[1:-1].replace("'",r"\u0027")
    content=Path(__file__).with_name('workspace.html').read_text('utf8')
    if content.count('__ROOT__')!=1:raise ValueError('入口模板有误')
    write_new(path,content.replace('__ROOT__',root).encode('utf8'))


def read_pages(file):
    website=file.name=='打开作品.html'
    base=check_path(file,roots=(OUT,),file=True).read_bytes()
    result={'/':base,'/index.html':base}
    if website:
        for rel in inventory():
            result['/'+rel]=check_path(file.parent/rel,roots=(OUT,),file=True).read_bytes()
    return result


class Page(BaseHTTPRequestHandler):
    timeout=12
    def do_GET(self):
        try:url=urlsplit(self.path)
        except ValueError:return self.send_error(400)
        if self.headers.get_all('Host')!=[f'127.0.0.1:{self.server.server_port}'] or url.scheme or url.netloc:
            return self.send_error(404)
        route=unquote(url.path)
        page=self.server.pages.get(route)
        if page is None:return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type','image/png' if route.endswith('.png') else 'text/html; charset=utf-8')
        self.send_header('Content-Length',str(len(page)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.end_headers()
        if self.command!='HEAD':
            try:self.wfile.write(page)
            except (ConnectionResetError,ConnectionAbortedError,BrokenPipeError):return
        self.server.used=time.monotonic()

    do_HEAD=do_GET

    def log_message(self,*args):
        pass


if __name__=='__main__':
    file=check_path(sys.argv[1],roots=(OUT,),file=True)
    if file.suffix.lower()!='.html':
        raise ValueError('只提供已生成的 HTML')
    with ThreadingHTTPServer(('127.0.0.1',0),Page) as server:
        server.pages=read_pages(file)
        server.used=time.monotonic()
        server.timeout=60.
        print(f'http://127.0.0.1:{server.server_port}/',sha256(server.pages['/']).hexdigest(),flush=True)
        while time.monotonic()-server.used<7200:
            server.handle_request()
