"""工坊本机客户端。只传结构化命令，不下载、转发、猜端口或在日志中输出口令。"""
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

PROTOCOL=1
LIMIT=8*1024*1024
OUTPUT=64*1024*1024
HINT='请在目标 Blender 中打开「千星工坊 → 和 AI 一起改 → 开启本机连接」，再点「连接自检」。'
ROOT=Path(os.environ.get('QIANXING_ROOT') or r'E:\AI\项目\创意\3D 工具\千星工坊').resolve()
WORK=Path(os.environ.get('QIANXING_WORK') or ROOT/'工作区').resolve()


def descriptor(pid=None):
    if pid is None and os.environ.get('QIANXING_PID'):
        pid=int(os.environ['QIANXING_PID'])
    folder=WORK/'连接'
    if pid is None:
        files=[p for p in folder.glob('*.json') if p.stem.isdecimal() and not p.is_symlink()]
        if len(files)>1:
            raise ValueError('检测到多份本机连接，请加 --pid 和目标窗口自检显示的进程编号')
        if not files:raise ValueError(HINT)
        pid=int(files[0].stem)
    if type(pid)!=int or pid<=0:
        raise ValueError('请指定目标 Blender 的进程编号')
    path=folder/f'{pid}.json'
    try:
        if path.is_symlink() or path.stat().st_size>4096:
            raise ValueError()
        d=json.loads(path.read_text(encoding='utf8'))
        if (not isinstance(d,dict) or d.get('protocol')!=PROTOCOL or d.get('pid')!=pid or
            type(d.get('port'))!=int or not 1<=d['port']<=65535 or
            not re.fullmatch(r'[0-9a-f]{64}',str(d.get('token',''))) or
            not re.fullmatch(r'[0-9a-f]{32}',str(d.get('sessionId','')))):
            raise ValueError()
    except (OSError,ValueError,TypeError):
        raise ValueError(HINT) from None
    return d


def _request(d,cmd,params):
    data=dict(protocol=PROTOCOL,command=cmd,token=d['token'],params=dict(params,sessionId=d['sessionId']))
    payload=json.dumps(data,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode('utf8')+b'\n'
    if len(payload)>LIMIT:
        raise ValueError('请求超过 8 MiB，请缩小本批操作')
    return payload


def invoke(command,params,pid=None,*,timeout=120):
    d=descriptor(pid)
    try:
        with socket.create_connection(('127.0.0.1',d['port']),timeout=3) as sock:
            sock.settimeout(timeout)
            sock.sendall(_request(d,command,params))
            with sock.makefile('rb') as stream:
                raw=stream.readline(OUTPUT+1)
    except OSError:
        raise ValueError('没有收到本机工坊的答复。'+HINT+' 如果正在写入，请先查版本和原 op_id，勿重复提交。') from None
    if not raw.endswith(b'\n') or len(raw)>OUTPUT:
        raise ValueError('工坊答复不全或超过 64 MiB。请检查连接并分页查询')
    reply=json.loads(raw)
    if not reply.get('ok'):
        raise ValueError(reply.get('error') or '工坊操作未完成')
    return reply['result']


def configuration():
    from .mcp_server import config
    interpreter=Path(sys.executable)
    if interpreter.stem.lower().startswith('blender'):
        interpreter=Path(sys.prefix)/'bin'/('python.exe' if os.name=='nt' else 'python3')
    if not interpreter.is_file():
        raise ValueError('请使用本机 Python 3 的 mcp_server.py --config 查看配置')
    args=['-B','-X','utf8',str(Path(__file__).with_name('mcp_server.py'))]
    return dict(config(args,str(interpreter)),message='已生成 MCP 配置。没有修改全局设置')


def loopback(server):
    """自检也实际经过 TCP、文件和分发器。主线程主动泵送，避免等自己的 timer。"""
    d=descriptor(os.getpid())
    if d['sessionId']!=server.session or d['port']!=server.server.getsockname()[1]:
        raise ValueError('连接信息已更新。'+HINT)
    start=time.monotonic()
    body=bytearray()
    with socket.create_connection(('127.0.0.1',d['port']),timeout=1) as sock:
        sock.sendall(_request(d,'tool',dict(tool='editor_status',arguments={})))
        sock.setblocking(False)
        while time.monotonic()-start<4:
            server.tick()
            try:block=sock.recv(65536)
            except BlockingIOError:continue
            if not block:break
            body.extend(block)
            if body.endswith(b'\n'):break
    if not body.endswith(b'\n'):raise ValueError(HINT)
    reply=json.loads(body)
    if not reply.get('ok') or reply['result'].get('pid')!=os.getpid() or not reply['result'].get('connected'):
        raise ValueError(reply.get('error',HINT))
    return dict(reply['result'],latency_ms=round((time.monotonic()-start)*1000,1),
                message=f'本机收发正常 · 进程 {os.getpid()}')
