"""只读资料库。所有入口均使用扫描得到的精确键，原文、图片和示例不参与 Python 导入。"""
import json
import os
import posixpath
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
ROOTS = (HERE / 'library', HERE.parent / 'reference_library')
CARD = '候船间/改动/art_knowledge_base.json'
RASTER = {'.webp', '.jpg', '.png', '.jpeg', '.gif'}
TEXT = {'.md', '.py', '.cs', '.c', '.inl', '.ps1', '.cpp', '.h', '.ts', '.js', '.lua', '.html', '.toml', '.txt', '.rst',
        '.svg', '.srt', '.vtt', '.hex', '.json', '.csv', '.tsv', '.patch', '.mjs', '.xml', '.glsl', '.request', '.jsonl', '.yaml', '.yml'}
# 中文目录词只用于把中文问题引向原作者的原文，检索还覆盖任何正文及文件名。
TAGS = {
    'blender_editor_color':'材质 染色 调色 强度 色号', 'editor_color':'调色操作 测试 颜色核对',
    'blender_editor_drag':'拖放 摆放 吸附', 'blender_editor_thumbs':'原图 缩略图 素材 图库',
    'alpha_chain':'多层透明 遮挡 镂空 实例', 'deep_well':'深井 纵深 遮挡 反例',
    'evaluated_geometry':'求值网格 修改器 变形 反例', 'hang_mount':'挂灯 悬挂 安装 反例',
    'ring_layout':'环形排列 布局', 'stage_flow':'分步搭建 场景',
    'assembly_repetition':'整栋重复 楼群 立面 店面 构图 屋顶 主体',
    'test_assembly_repetition':'重复铺面 旋转 缩放 楼层 结构 反例',
    'test_landmark':'地标 参考图 定位 反例', 'test_painting_fit':'图案 拟合 反例',
    'test_dressing':'陈设 摆放 重复 反例', 'test_planting':'种植 植被 反例',
    'test_visibility':'视线 通透 遮挡 反例', 'test_collection_visibility':'集合 隐藏 反例',
    '示例场景':'单组 导出 编号 球体 方块 原始参数',
    'grouped_export':'分组 读写', 'static_export':'独立静态件 离线导出',
    'preserving_export':'保留结构 原文件 回读', 'preview_identity':'预览 一致性 核对',
    '2d-primitive-art':'平面 招牌 拼图 像素画 二维 图元 颜色 线稿 拟合',
    'art-comparisons':'前后对照 同机位 比较 图片 展厅 入口 正反例 遮挡',
    'backend-compatibility':'格式 坐标 转换 兼容',
    'blender-editor':'编辑器 手改 拖放',
    'building-art-cases':'配色 对比 正反例 案例 反例 建筑 商店 转角 商业 地铁 站口 车库 公寓 暖石 铜色 钢架 色号 失败 黄色 横杆',
    'building-art-color-study':'建筑 配色 色号 商店 地铁 对照 原图 研究',
    'building-art-direction':'造型 建筑 屋顶 房子 盒子 纸壳 窗户 挑檐 深度 立面 体量 形状',
    'decoration-review':'摆设 陈设 装饰 道具 检查 穿插',
    'dressing-repetition':'摆设 重复 陈设 道具 节奏',
    'folded-painting':'折画 折面 图案 花纹 贴图 角度',
    'gameplay-and-interior-guide':'室内 玩法 楼梯 通道 尺度',
    'geometry-and-visual-qa':'检查 挡路 画面 过曝 净空 几何 空隙',
    'getting-started':'入门 安装 尺寸 例子',
    'gil-editing':'关卡 存档 格式', 'gil-mcp':'存档 协作', 'gil-opengil':'存档 编辑',
    'hero-props':'主道具 战机 翅膀 飞船 对称 飞行器 组装 爆炸图 机翼',
    'interior-art-direction':'室内 家具 生活感 动线',
    'lighting-and-atmosphere':'灯光 光照 气氛 氛围 夜晚 天空 光影 试光',
    'macro-worldbuilding-guide':'场景 规划 远景 地标 城市',
    'modeling-cases':'案例 建模 参考 轮廓 指引 搭建',
    'planting':'植被 树木 花草 植物',
    'prefab-assemblies':'装配 组合 组装 模块 接缝',
    'prefab-cheatsheet':'素材 原生 编号 尺寸 贴合',
    'primitive-building-and-dressing':'白模 陈设 建筑 基础体',
    'primitive-scene-prompts':'描述 场景 提示词 白模',
    'region-style-guides':'璃月 蒙德 稻妻 枫丹 须弥 纳塔 雪山 风格 地区 建筑 材料 配色 檐角 例外',
    'road-bend-example':'道路 弯道 转弯 案例',
    'roads-and-terrain':'道路 地形 斜坡',
    'room-entry-example':'房间 入口 楼梯 净空 案例',
    'routes-and-capabilities':'工作流 路线',
    'scene-craftsmanship':'参考图 工艺 接缝 转角',
    'scenic-composition':'焦点 构图 视线 空隙 留白 主次',
    'scenic-prefab-recipes':'选材 素材 景观',
    'shape-language':'形状 造型 语言 轮廓 剪影 比例 负空间',
    'valley-loop-example':'山谷 环路 案例',
    'visibility':'视线 遮挡 可见性',
    'entry':'入口 遮挡 展厅 例图', 'cat-battleship':'猫猫战舰 展示 作品 图库',
    'harbour-night':'夜港 维港夜景 港口 作品 图库',
    'island-city':'海岛城邦 作品 图库', 'hilltop-pavilion':'山亭 吴山天风 作品 图库',
    'art_knowledge_base':'色号 正反例 失败 禁用 适用条件 地区 配色',
    'compare_01_palette_only':'只改配色', 'compare_02_depth_window_only':'窗户进深',
    'compare_03_day_vs_night':'白天 夜晚', 'compare_04_clutter_vs_clean':'陈设 杂乱 整洁',
    'strip_00_3regions_clay_silhouette':'灰模 剪影 轮廓', 'strip_01_3regions_exterior':'地区 外观',
    'strip_02_3regions_interior':'地区 室内', 'strip_03_day_dusk_night':'白天 黄昏 夜晚'
}
HALLS={'liyue_eave':'璃月挑檐 木构','fontaine_arch':'枫丹拱券 石拱','inazuma_ishigaki':'稻妻石垣 石墙'}
for code,title in HALLS.items():
    TAGS['waiting_hall_'+code]=title+' 候船间 工程 样件'
    TAGS['placements_'+code]=title+' 候船间 摆放表 素材'
for stem in ('strip_00_3regions_clay_silhouette','strip_01_3regions_exterior','strip_02_3regions_interior'):
    TAGS[stem]+=' 璃月挑檐 枫丹拱券 稻妻石垣 候船间'
TAGS.update({'scene-dressing.zh-CN':'搭景 场景布置 陈设 布景',
             'mechanical-decomposition':'机械拆解 转轴 轴心 运动部件',
             'modeling-strategy':'建模策略 构件拆解 轴心','reference-reconstruction':'参考图还原 轮廓拆解 转轴'})
TERMS = {'马头墙':'matouqiang','江南水乡':'jiangnan','地中海海港':'mediterranean','地中海':'mediterranean',
         '水乡':'canal town','赛博朋克':'cyberpunk','霓虹小巷':'neon alley','浮空岛':'floating sky islands',
         '现代城市':'modern city','中世纪':'medieval','茶馆':'teahouse','酒馆':'tavern','雪山':'dragonspine',
         '吊脚':'stilt','拱桥':'humpback bridge','山墙':'gable','窗棂':'lattice','灯笼':'lantern',
         '璃月':'liyue','蒙德':'mondstadt','稻妻':'inazuma','枫丹':'fontaine','须弥':'sumeru',
         '纳塔':'natlan','地铁':'subway','转角':'corner','车库':'garage','办公':'office','公寓':'apartment',
         '色号':'#','配色':'palette','遮挡':'occlu','灯光':'light','侧面':'side','轮廓':'silhouette',
         '正反例':'counterexample','反例':'counterexample','失败':'failure','屋顶':'roof','窗':'window',
         '飞船':'skyfin','机翼':'wing','入口':'entrance','铜色':'copper','翼尖':'tip','细线':'thin'}
LINKS = re.compile(r"""\]\(\s*<?([^)\r\n#>]+)|(?:href|src)\s*=\s*["']([^"'#]+)["']""",re.I)

OLD = ('案例库/成品/', '案例库/样板/')

@lru_cache(maxsize=1)
def old_cases():
    """只在首次查资料时接入旧键。每个已知目录读一次，绝不遍历外面的整个项目。"""
    if not __package__ or '.' not in __package__:
        return {}
    from ..config import LIBRARY
    if len(LIBRARY.parents)<3 or LIBRARY.parents[1].name!='本地素材库':
        return {}
    project=LIBRARY.parents[2]
    try:
        names=(HERE/'旧作品目录.txt').read_text(encoding='utf-8-sig').splitlines()
    except (OSError,UnicodeError):
        return {}
    folders={}
    for name in names:
        if not name.startswith(('成品/','样板/')) or ':' in name or '\\' in name or '..' in name.split('/'):
            continue
        folder,_,leaf=name.rpartition('/')
        folders.setdefault(folder,set()).add(leaf)
    result={}
    for folder,allowed in folders.items():
        root=project/folder
        try:
            if root.resolve()!=root or root.is_symlink():
                continue
            with os.scandir(root) as entries:
                for row in entries:
                    if row.name in allowed and row.is_file(follow_symlinks=False):
                        result['案例库/'+folder+'/'+row.name]=root/row.name
        except (OSError,RuntimeError):
            continue
    return result

def originals_folder():
    """开发区独立运行时也按同一套本地素材库定位，不从请求接收外部目录。"""
    if __package__ and '.' in __package__:
        from ..config import ROOT, LIBRARY
        choices=[ROOT/'资料原文']
        if len(LIBRARY.parents)>=3 and LIBRARY.parents[1].name=='本地素材库':
            choices.append(LIBRARY.parents[2]/'千星工坊/资料原文')
        for folder in choices:
            if folder.is_dir() and not folder.is_symlink() and folder.resolve()==folder:
                return folder
    return None

def original_files(folder,prefix='资料原文/'):
    # 不跟随符号链接、联接点或隐藏的版本目录。
    with os.scandir(folder) as entries:
        for row in sorted(entries,key=lambda e:e.name):
            if row.name.startswith('.') or row.name in ('__pycache__','_清理工作','$RECYCLE.BIN'):
                continue
            p=Path(row.path)
            if row.is_symlink() or p.resolve()!=p:continue
            if row.is_dir(follow_symlinks=False):
                yield from original_files(p,prefix+row.name+'/')
            elif row.is_file(follow_symlinks=False) and p.suffix not in ('.pyc','.pyo'):
                yield prefix+row.name,p

@lru_cache(maxsize=1)
def catalog():
    result = {}
    for root in ROOTS:
        if not root.is_dir():
            continue
        if root.is_symlink() or root.resolve()!=root:
            raise ValueError('资料根目录不能是链接')
        for path in sorted(root.rglob('*')):
            if '__pycache__' in path.parts or not path.is_file() or path.suffix in ('.pyc','.pyo'):
                continue
            if path.resolve()!=path or path.is_symlink():
                raise ValueError('资料库含跨目录链接')
            key = path.relative_to(root).as_posix()
            if key in result:
                raise ValueError('不同资料库的路径重名 '+key)
            result[key]=path
    external=originals_folder()
    if external:result.update(original_files(external))
    for key,path in old_cases().items():
        result.setdefault(key,path)
    return result

def source_path(key):
    if isinstance(key,str) and key.startswith(OLD):
        path=catalog().get(key)
        try:
            if path and path.is_file() and not path.is_symlink() and path.resolve()==path:
                return path
        except (OSError,RuntimeError):
            pass
        return None
    if not isinstance(key,str) or key not in catalog():
        raise ValueError('请使用检索结果中完整的资料键')
    path=catalog()[key]
    if path.resolve()!=path or path.is_symlink() or not path.is_file():
        raise ValueError('资料缺失或被重定向，请重新安装')
    return path

def content(path):
    if path.suffix.lower() not in TEXT and not path.name.startswith(('LICENSE','NOTICE','Gemfile')):
        return ''
    return path.read_bytes().decode('utf-8-sig',errors='replace')

@lru_cache(maxsize=1)
def index():
    # 旧车数千件的清单和嵌入模型的 HTML 跨块检索，避免把数百 MB 大小的材料常驻内存。
    result={}
    for key,p in catalog().items():
        result[key]=''
        if kind(p)!='text':
            continue
        try:
            path=source_path(key)
            if path and not (key.startswith('案例库/') and path.stat().st_size>524288):
                result[key]=content(path).casefold()
        except OSError:
            if not key.startswith(OLD):raise
    return result

def kind(path):
    return 'image' if path.suffix.lower() in RASTER else 'text' if path.suffix.lower() in TEXT or path.name.startswith(('LICENSE','NOTICE','Gemfile')) else 'file'

@lru_cache(maxsize=1)
def links():
    out = {k: set() for k in catalog()}
    # 旧样板的大量同目录关联一次分组，避免对每份模型重新扫整库。
    siblings={}
    for key in out:
        if key.startswith('案例库/'):
            siblings.setdefault(posixpath.dirname(key),[]).append(key)
    def connect(a,b):
        if a!=b and a in out and b in out:
            out[a].add(b)
            out[b].add(a)
    for key,path in catalog().items():
        if path.suffix.lower() in ('.md','.html','.htm'):
            real=source_path(key)
            if real is None:continue
            for hit in LINKS.finditer(content(real)):
                name=unquote(hit.group(1) or hit.group(2)).split('#')[0].split('?')[0]
                name=re.split(r"""\s+["']""",name.strip())[0].replace('\\','/')
                if ':' not in name and not name.startswith('/'):
                    target=posixpath.normpath(posixpath.join(posixpath.dirname(key),name))
                    n=2 if key.startswith('资料原文/') else 1
                    if key.split('/')[:n]==target.split('/')[:n]:
                        connect(key,target)
                        if key.startswith('案例库/'):
                            targets=[target]
                            for src,dest in [('案例库/源码/','造型与摆放/'),('案例库/样板/能力吸收/构件/','构件/'),
                                             ('案例库/样板/第四阶段/贴图试验/提灯同预算/','提灯同预算/')]:
                                if (target+'/').startswith(src):targets.append(dest+target[len(src):])
                            for prefix in targets:
                                connect(key,prefix)
                                if prefix not in out:
                                    for item in out:
                                        if item.startswith(prefix.rstrip('/')+'/'):connect(key,item)
        if key.startswith('案例库/'):
            if key.endswith('/README.md') and '07 已有成功案例' in key:
                for other in out:
                    if other.startswith('提灯同预算/') and other.endswith('.html') or other.startswith('构件/') and other.endswith('.blend'):
                        connect(key,other)
            for other in siblings[posixpath.dirname(key)]:
                connect(key,other)
        if key.startswith('疯狂世界/examples/'):
            folder=key.split('/')[2]
            for other in out:
                if other.startswith('疯狂世界/examples/'+folder+'/') or other.startswith('疯狂世界/assets/'+folder+'/'):
                    if folder!='gallery' or other.endswith('/entry.webp'):
                        connect(key,other)
        if key.startswith('疯狂世界/tests/'):
            base='疯狂世界/'
            name=path.stem.removeprefix('test_')
            connect(key,base+'tests/regression/README.md')
            for candidate in (name, 'check_'+name, 'blender_'+name):
                connect(key,base+'scripts/'+candidate+'.py')
            for related in {
                'alpha_chain':('scripts/check_visibility.py','references/visibility.md'),
                'hang_mount':('references/decoration-review.md','scripts/check_dressing.py'),
                'assembly_repetition':('references/dressing-repetition.md','scripts/audit_scene.py'),
                'geometric_art':('references/2d-primitive-art.md',),
                'painting_fit':('scripts/fit_painting_ellipses.py','references/2d-primitive-art.md'),
                'landmark':('references/scenic-composition.md',),
                'visibility':('references/visibility.md',),
                'dressing':('references/dressing-repetition.md',),
            }.get(name,()):
                connect(key,base+related)
        if key.startswith('疯狂世界/scripts/offline_gia/'):
            connect(key,'疯狂世界/scripts/offline_gia/使用说明.md')
        if key.startswith('临水茶铺/'):
            connect(key,key.replace('/白天/','/灯下/'))
            connect(key,key.replace('/灯下/','/白天/'))
        if key.startswith('候船间/'):
            connect(key,CARD)
            for code in HALLS:
                if path.stem in ('waiting_hall_'+code,'placements_'+code):
                    connect(key,'候船间/样件/waiting_hall_'+code+'.blend')
                    connect(key,'候船间/样件/placements_'+code+'.json')
                    for other in out:
                        if other.startswith('候船间/') and '3regions_' in other:connect(key,other)
    return {k:sorted(v,key=lambda name:(kind(catalog()[name])!='image', '/examples/' not in name,name)) for k,v in out.items()}

def describe(key):
    path=source_path(key)
    if path is None:
        return dict(key=key,kind='missing',title='本机未找到这份旧作品，已跳过',path='',related=[])
    return dict(key=key,title=TAGS.get(path.stem,path.name),kind=kind(path),related=links()[key])

def read(key,start=1,lines=None):
    if type(start)!=int or start<1 or (lines is not None and (type(lines)!=int or lines<1)):
        raise ValueError('起始行和行数请填正整数')
    info=describe(key)
    if info['kind']=='missing':
        return info
    path=catalog()[key]
    info.update(bytes=path.stat().st_size,path=str(path))
    related=info.pop('related')
    if info['kind']=='text':
        # 保留每个换行符。单行 HTML 等只增加分段位置，不往正文插入任何字符。
        text=content(path).splitlines(keepends=True)
        if any(len(s)>8192 for s in text):
            text=[s[i:i+8192] for s in text for i in range(0,len(s),8192)]
            info['pagination']='超长行每 8192 字分段，按 next_start 续读，原样拼接 content 即为原文'
        if start>max(1,len(text)):
            raise ValueError('起始行超过原文长度')
        end=start-1
        used=0
        while end<len(text) and (lines is None or end-start+1<lines):
            length=len(text[end])
            if used+length>24000:break
            end+=1
            used+=length
        info.update(content=''.join(text[start-1:end]),start=start,end=end,total_lines=len(text),
                    remaining_lines=len(text)-end,remaining_chars=sum(map(len,text[end:])),
                    next_start=end+1 if end<len(text) else None)
    elif info['kind']=='image':
        info['picture']=str(path)
    info['images']=[key] if info['kind']=='image' else [k for k in related if kind(catalog()[k])=='image']
    info['related']=related
    return info

def page_message(doc):
    if doc['kind']=='missing':return doc['title']
    msg='已读取 '+doc['key']
    if doc.get('remaining_lines'):
        msg+=f" · 还剩 {doc['remaining_lines']} 行、{doc['remaining_chars']} 字，下一页从 {doc['next_start']} 开始"
    return msg

def illustrations(result,actor,offset=0):
    """原图分批随正文发送，不缩放。图页可以只用 document 与 image_offset 续取。"""
    doc=result.get('document',{})
    keys=doc.get('images',[])
    if type(offset)!=int or not 0<=offset<=len(keys):
        raise ValueError('配图起点超出范围')
    if actor=='user' or not keys:return result
    sent=[]
    data=[]
    size=0
    for key in keys[offset:]:
        path=source_path(key)
        if path is None:break
        n=path.stat().st_size
        if sent and size+n>6000000:break
        if n>16*1024*1024:
            # 原图保留在原处，不能为了传输限制而重编码。
            result['image_notice']='原图超出单张传输限制，请按原路径打开 '+str(path)
            break
        img=media(key)
        if img is None:break
        size+=n
        sent.append(key)
        data.append(img)
    more=len(keys)-offset-len(sent)
    result.update(media=data,media_keys=sent,remaining_images=more,
                  next_image_offset=offset+len(sent) if more and sent else None)
    if more:result['message']+=f' · 还剩 {more} 张原图'
    return result

def media(key):
    import base64
    path=source_path(key)
    if path is None:return None
    if path.suffix.lower() not in RASTER or path.stat().st_size>16*1024*1024:
        raise ValueError('只能读取资料库中不超过 16 MiB 的原图')
    mime='image/'+{'.jpg':'jpeg'}.get(path.suffix.lower(),path.suffix.lower()[1:])
    return dict(type='image',mimeType=mime,data=base64.b64encode(path.read_bytes()).decode('ascii'))

@lru_cache(maxsize=1)
def cards():
    return json.loads(source_path(CARD).read_bytes())

def score(text,q):
    s=text.casefold()
    if not q:return 1
    return (60 if q in s else 0)+sum(4 for token in q.split() if len(token)>1 and token in s)+sum(
        1 for token in set(re.findall(r'(?=([\u3400-\u9fff]{2}))',q)) if token in s)

@lru_cache(maxsize=2048)
def _in_file(path,signature,needle):
    # 二进制定位后再按 read 的分页方式计算段落号。重叠窗口保住跨块词。
    encoded=needle.encode('utf8')
    ascii_case=any(97<=c<=122 for c in encoded)
    carry=b''
    with path.open('rb') as stream:
        while data:=stream.read(512*1024):
            block=carry+data
            if encoded in (block.lower() if ascii_case else block):return True
            carry=block[-(len(encoded)-1):] if len(encoded)>1 else b''
    return False

def search(question,limit,offset,preferences):
    q=question.casefold().strip().replace('\\','/')
    aliases=set(v for k,v in TERMS.items() if k in q)
    result=[]
    for key,path in catalog().items():
        if not q:
            result.append((0,key))
            continue
        title=TAGS.get(path.stem,'')
        name=key.casefold()
        meta=score(name+' '+title,q)
        raw=index()[key]
        rank=score(raw,q) if raw else 0
        if raw and aliases:
            hits=sum(1 for a in aliases if a in raw)
            if hits:rank+=min(48,18+6*hits)
        if not raw and key.startswith('案例库/') and kind(path)=='text' and not meta:
            path=source_path(key)
            if path is None:continue
            try:
                st=path.stat()
                if st.st_size>524288 and _in_file(path,(st.st_mtime_ns,st.st_size),q):rank=60
            except OSError:
                if key.startswith(OLD):continue
                raise
        if not meta and not rank:continue
        bonus=sum((3 if x['like'] else -3) for x in preferences if x['reason'].casefold() in (title.casefold()+raw))
        value=rank+meta*3+bonus
        if q==name or name.endswith('/'+q):value+=5000
        elif len(path.name)>=6 and path.name.casefold() in q:value+=500
        if key.startswith('疯狂世界/references/') and (meta or rank>=60):
            value+=60+sum(18 for word in title.split() if word in q)
        if key.startswith('资料原文/'):
            origin=name.split('/')[1]
            if origin in q:value+=400
            if path.suffix.lower() in ('.md','.html','.txt','.srt','.vtt'):
                value+=12
                if path.name.casefold() in ('readme.md','skill.md') and q==origin:value+=100-len(path.parts)
                if 'follow_along' in name and path.parent.name.lower() in q:value+=100
            if path.name.startswith(('LICENSE','NOTICE')) and not any(t in q for t in ('licen','notice','版权','许可')):value-=40
        if kind(path)!='text' and not q in name:value-=60
        result.append((value,key))
    result.sort(key=lambda x:(-x[0],x[1]))
    items=[]
    for _,key in result[offset:]:
        if len(items)>=limit:break
        item=describe(key)
        if item['kind']!='missing':items.append(item)
    return items,len(result)
