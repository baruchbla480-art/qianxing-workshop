"""本机 Node 24 运行 Pascal 的原始模块。无网络服务，无安装步骤。

每个 Worker 只接收 JSON 数据。入口由调用代码固定在当前包内。冷启动一次，
后续标注在同一独立进程里按行求值。读管道的线程不访问 Blender。
"""
from __future__ import annotations
import atexit
import collections
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading

ROOT = Path(__file__).resolve().parent


def arguments(entry):
    node = os.environ.get('QIANXING_NODE') or shutil.which('node')
    if not node or not Path(node).is_file():
        raise ValueError('缺少 Node 24，请在千星工坊设置里检查 QIANXING_NODE')
    script = (ROOT/entry).resolve()
    if not script.is_relative_to(ROOT) or not script.is_file() or script.suffix not in ('.mjs','.ts'):
        raise ValueError('Pascal 入口应为包内已安装的脚本')
    return [node,'--import',(ROOT/'register.mjs').as_uri(),str(script)]


def options():
    env = os.environ.copy()
    for key in ('NODE_OPTIONS','NODE_PATH','NODE_EXTRA_CA_CERTS'):
        env.pop(key,None)
    env.update(NODE_DISABLE_COMPILE_CACHE='1',NODE_ENV='production',NO_COLOR='1')
    return dict(cwd=ROOT,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def _line_reader(stream, results):
    try:
        for line in stream:
            results.put(line)
    finally:
        results.put(None)


def _error_reader(stream, messages):
    for line in stream:
        messages.append(line.decode('utf8',errors='replace').strip())


class Worker:
    """按请求顺序一问一答。应用退出或插件注销时关闭，只收尾自己创建的进程。"""
    def __init__(self, entry):
        self.entry=entry
        self.process=None
        self.lock=threading.RLock()
        self.readers=[]
        atexit.register(self.close)

    def _open(self):
        self.lines=queue.SimpleQueue()
        self.errors=collections.deque(maxlen=40)
        proc=subprocess.Popen(arguments(self.entry),stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,**options())
        self.process=proc
        self.readers=[threading.Thread(target=fn,args=(stream,dest),daemon=True)
                      for fn,stream,dest in ((_line_reader,proc.stdout,self.lines),
                                             (_error_reader,proc.stderr,self.errors))]
        for reader in self.readers:
            reader.start()

    def _diagnostic(self):
        info=next((s for s in reversed(tuple(self.errors)) if 'Error' in s or '错误' in s),'')
        return info[:420]

    def call(self,payload,*,timeout=20):
        raw=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
        with self.lock:
            try:
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self._open()
                self.process.stdin.write(raw+b'\n')
                self.process.stdin.flush()
                line=self.lines.get(timeout=timeout)
                if line is None:
                    self.close()
                    raise ValueError('Pascal 进程已退出。'+self._diagnostic())
                result=json.loads(line)
                if not isinstance(result,dict) or type(result.get('ok'))!=bool:
                    raise ValueError('Pascal 结果没有回执')
            except queue.Empty as exc:
                self.close()
                raise ValueError('本机 Pascal 求值超时，未修改稿件') from exc
            except (OSError,UnicodeError,json.JSONDecodeError) as exc:
                self.close()
                raise ValueError('本机 Node 24 无法读取 Pascal 结果。'+str(exc)) from exc
            if not result['ok']:
                raise ValueError(result.get('message','输入未通过 Pascal 原版校验'))
            return result['value']

    def close(self):
        with self.lock:
            if self.process is None:
                return
            proc,self.process=self.process,None
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)
            for thread in self.readers:
                thread.join(timeout=1)
            self.readers=[]
            proc.stdout.close()
            proc.stderr.close()
