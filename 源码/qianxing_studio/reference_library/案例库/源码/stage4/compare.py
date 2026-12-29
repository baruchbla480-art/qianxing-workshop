"""同机位、同光线，已核对的实物包才能作为回读侧。"""
from __future__ import annotations

from pathlib import Path
from .safe import digest,check_path,serialize
from .web import publish,candidate
from .scene import model
from .delivery import TITLES
from .replay import web_input,comparison,readback


def pair(left,right,title,note,explain,*,view='main',study=False):
    return dict(left=left,right=right,title=title,view=view,note=note,explain=explain,study=study)


def single_view(a,b,target):
    rows,identity=web_input(a)
    vals,b_identity=web_input(b)
    return publish(target,[candidate('A',a['p'],rows,identity,source=a),candidate('B',b['p'],vals,b_identity,source=b)],
                   extra=dict(studio=True,base=identity))


def gallery(source,packages,target,*,blend,edits=None,studies=True):
    scene,identity=web_input(source)
    data=[comparison('src','活稿',source,scene,detail='按这次保存的 Blender 实际求值几何重建。贴图和灯光采用本地显示。')]
    reads={};stats={}
    for k,(request,path) in packages.items():
        doc,rows,report=readback(request,path,blend=blend,live_source=source)
        if k!=doc['variant']:raise ValueError('档名和实际回读不一致')
        reads[k]=rows;stats[k]=report
        data.append(comparison(k,TITLES[k]+'回读',source,rows,report))
    pairs=[]
    def add(left,right,title,note,explain,**kwargs):
        if {left,right}<={o['code'] for o in data}:pairs.append(pair(left,right,title,note,explain,**kwargs))
    add('src','near','活稿与近看回读','拖动中线，比门洞、侧窗和檐角。点实物看来源。',
        '同角度、同光照。回读侧使用实际 GIA 的装饰和原生编号。水纹与灯罩自发光留在本地预览。镂空茶招和斜山墙按有厚度的原生三角板重组。')
    def count(k):return stats[k]['counts']
    if 'near' in reads and 'light' in reads:
        diff=count('near')['decorations']-count('light')['decorations']
        add('near','light','近看与轻量',f'轻量省 {diff} 件。看瓦垄、挑角、栈道和货架。',
            '门洞、主窗、柜台、原生整件、招牌红印与路线都保留。瓦垄和拼缝变疏，茶罐盖、花簇和木椽简化，挑角改用实心斜板，水面仍是静态装饰。')
    if 'sign' in reads and 'light' in reads:
        fee=count('sign')['decorations']-count('light')['decorations']
        n=count('sign')['hosts']
        add('light','sign','只换回精细茶招',f'加 {fee} 件换回细圈和杯把，共 {n} 组。',
            '只换回环形描边和杯把。保留同一块印记、叶片、灯、门墙和其余用料。拖到杯把旁可看见折角差异。',view='sign')
    if 'sign' in reads:
        add('src','sign','活稿与保细招回读','保留茶招细节，整店用轻量拼法。','按包装饰逐件重建。近看时瓦垄、地板和货架会更简洁。右侧的水面为文件里的实色面。')
    if 'raw' in reads:
        add('raw','near','逐件与重组','逐件直转仅作基线。看山墙、茶招和连续栏杆。','逐件直转把网格切成薄片，挑角和茶招有异色重面风险，不作安装候选。近看重组改用实心斜板与长方体，连续扶手只合并同向、相接且同材质的部分。挑角的瓦底和边条向接缝内延长 2 毫米。',view='shore')
    if studies:
        white=model(dict(source['p'],display='white'))
        white={k:r for k,r in white.items() if r['g'] not in {'pond','tree','life'} and r['o'] not in
               {'work','orders','shelf.goods','interior.lamps'}}
        data.append(dict(comparison('white','白模结构',source,white,
                 detail='自建结构按实际参数生成。灯和长椅以简单体块表示，仅此视图使用占位形状。'),white=True,badge='占位与自建'))
        add('white','src','白模与混搭','看白模开口、挂灯的落点和真实长椅。','保留墙体、屋面、门口与室内动线。右侧原生件用本机已核实网格和贴图，左侧只看结构和占位。',study=True)
        bare=model(dict(source['p'],life=False))
        data.append(dict(comparison('bare','陈设前',source,bare,detail='由相同结构参数生成，只略去备货、花盆和部分茶罐。'),badge='基本陈设'))
        add('bare','src','柜台整理前后','留住端茶和过人的空间，把货分到柜上和架里。',
            '后柜空格补配对茶罐，临街窄柜放样茶，柜台左侧只叠三包待取的货。店外在檐下添盆栽与箱桶。主结构、柜台和窗景不动。',view='inside',study=True)
    if edits:
        record={'src':source}
        for key,label,live,note,explain,view,*before in edits:
            if live['lineage_id']!=source['lineage_id'] or live['project_id']!=source['project_id']:
                raise ValueError('续改样例跨代次')
            art,uid=web_input(live)
            data.append(dict(comparison(key,label,live,art,identity=uid),badge='改稿副本'))
            left=before[0] if before else 'src'
            if left not in {r['code'] for r in data[:-1]}:raise ValueError('缺改动前的实物。'+left)
            a=record[left];b=live
            if b['revision']<=a['revision'] or a['instance_id']!=b['instance_id']:
                raise ValueError('连续改稿的修订顺序或建筑实例不一致')
            changed=sorted(k for k in a['parts'].keys()|b['parts'].keys() if a['parts'].get(k)!=b['parts'].get(k))
            record[key]=b
            add(left,key,label,note,explain,view=view,study=True)
            pairs[-1]['changed']=changed
            if changed==['awn.lamp.L']:
                x,y,z=a['parts']['awn.lamp.L']['m'][3:12:4]
                # 近景要对准变动的一盏。左右共用补拍位置，另一灯可从门前机位复核。
                pairs[-1].update(view='detail',closeup=[[x+.42,y-2.57,z+.12],[x,y,z+.39],42])
            pairs[-1]['steps']=[dict(title=r['title'],before=r.get('before'),after=r.get('after'),
                                    count=len(r['parts'])) for r in b['history'][len(a['history']):]]
    if not pairs and len(data)>=2:
        add('src',data[1]['code'],'活稿与本次回读','两边同步，点实物查看对应部位。',
            '来自同一次保存。网页使用近似光照，游戏材质和碰撞另验。')
    if not pairs:raise ValueError('缺少已核对的对照物')
    lamps=[]
    for name in ['awn.lamp.L','awn.lamp.R','shade.0','shade.1']:
        x,y,z=scene[name]['m'][3:12:4]
        lamps.append([x,y,z+(.178 if name.startswith('awn') else 0)])
    bx,by,bz=scene['street.light']['m'][3:12:4]
    lamps.append([bx+.005,by-1.143,bz+2.483])
    return publish(target,data,page='compare',extra=dict(base=identity,pairs=pairs,lights=lamps))
