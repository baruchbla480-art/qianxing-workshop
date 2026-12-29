"""只供隔离窗口导出。重开刚保存的工作快照，按原版本打包并制作同角度对照。"""
from pathlib import Path
import os,sys,json,traceback
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4.safe import DRAFT,write_new,digest,check_path,room
from stage4.delivery import read_source,produce
from stage4.compare import gallery


def main(d):
    def step(name):
        if (d/'取消').exists():raise ValueError('本次已取消，保留上次交付和工作快照')
        with check_path(d/'步骤.txt',roots=(d,)).open('a',encoding='utf8') as f:f.write(name+'\n')
    task=json.loads(check_path(d/'任务.json',file=True).read_bytes())
    fp=check_path(d/'工作快照.blend',file=True)
    if str(fp)!=task['input']['path'] or digest(fp.read_bytes())!=task['input']['sha256']:
        raise ValueError('工作快照在开始前有变化')
    step('重开实物');room()
    source=read_source(fp)
    if task['version']!=source['version']:raise ValueError('保存与重开内容不一致')
    level=task['level']
    step('转换与两次独立回读')
    req=d/'请求';dest=d/'包'
    rep=produce(source,level,req,dest,budget=task['budget'] or None,blend=fp)
    step('生成同角度对照')
    h=gallery(source,{level:(req/'request.json',dest)},d/'实物对照.html',blend=fp,studies=False)
    step('核对完成')
    write_new(d/'结果.json',dict(**rep,ok=True,html=h))


if __name__=='__main__':
    home=check_path(os.environ['STAGE4_SESSION'],roots=(DRAFT,))
    d=check_path(sys.argv[1],roots=(home/'本地候选',))
    try:main(d)
    except Exception as ex:
        traceback.print_exc()
        write_new(d/'结果.json',dict(ok=False,error=str(ex),in_game_verified=False))
        raise SystemExit(1)
