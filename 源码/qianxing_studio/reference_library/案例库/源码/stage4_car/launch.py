"""只从新建第四阶段工程启动，始终在独立进程中打开可写副本。"""
from datetime import datetime
import sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4_car.paths import *

def resolve(arguments):
    def resume(path):
        p=scoped(path,EDITABLE)
        guard(p.suffix.lower()=='.blend' and p.is_file(),'请拖入第四阶段汽车试改或续改目录内的 .blend。')
        # 若上次在复制后、首个窗口启动前中断，仍应建立新的代次。
        return p,ART.is_file() and sha(p)==sha(scoped(ART,(WORK,)))
    if arguments and arguments!=['--try']:
        guard(len(arguments)==1,'一次只打开一份第四阶段车稿。')
        return resume(arguments[0])
    if not arguments and EDIT.exists():
        return resume(EDIT)
    src=scoped(ART,(WORK,))
    guard(src.is_file(),'缺少第四阶段独立车稿。')
    name=EDIT
    if arguments:
        stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
        name=TRY.parent/f'试改-{stamp}-{uuid.uuid4().hex[:6]}.blend'
    path=scoped(name,EDITABLE,new=True)
    write(path,src.read_bytes())
    guard(sha(path)==sha(src),'复制期间基准车稿已变化。')
    return path,True


def main():
    check_memory()
    p,new=resolve(sys.argv[1:])
    isolated(SRC/'panel.py',['--initial'] if new else [],blend=p,gui=True)
    print('已在新的独立 Blender 打开',p)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(str(e),file=sys.stderr)
        raise SystemExit(1)
