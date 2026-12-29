"""逐件、逐变换核账。界面上的源件数、请求行数、装饰和总记录数分别计算。"""
from __future__ import annotations
import gc
from collections import Counter,defaultdict
from .paths import *


def _read(source,package,historical):
    if historical:
        guard((source,package) in [(BASE/'转换请求'/f,OLD/f) for f in ORIG.values()],'旧版只对照原高两档。')
        scoped(source,(BASE,));scoped(package,(OLD,))
    else:
        scoped(source,(WORK,DRAFT));scoped(package,(PUBLIC,DRAFT,WORK))
    for directory,files in ((source,('request.json','source.json')),(package,('result.json','readback.json',
                             'candidate.gia','candidate.gia.manifest.json'))):
        for f in files:scoped(directory/f,(directory,))
    req=load(source/'request.json')
    src=load(source/'source.json')
    res=load(package/'result.json')
    rb=load(package/'readback.json')
    guard(res['ok'] is True and res['mode']=='grouped' and res['in_game_verified'] is False and
          all(res['verification'][k] for k in ('node','python','source_checked')),'结果缺少本地双回读验证。')
    for k,n in res['sha256'].items():
        guard(k in ('candidate.gia','candidate.gia.manifest.json','readback.json')
              and sha(package/k)==n,k+' 文件摘要不符。')
    guard(set(res['sha256'])=={'candidate.gia','candidate.gia.manifest.json','readback.json'},'文件清单缺项。')
    guard(res['request_sha256']==sha(source/'request.json'),'候选和源请求不一致。')
    if historical:
        guard(src['request_sha256']==res['request_sha256'] and req['live_digest']==BASE_DIGEST,'原高来源不符。')
    else:
        guard(req['project_id']==PROJECT and sha(source/'source.json')==req['source_sha256'] and
              src['origin']['blend_sha256']==BASE_HASH and req['live_digest']==src['live_digest'],'配套源表已变。')
    return req,src,res,rb


def inspect(name,source,package,*,historical=False):
    req,src,res,rb=_read(source,package,historical)
    rows={p['part_id']:p for p in req['parts']}
    source_parts={p['part_id']:p for p in src['parts']}
    association={p:k for k,r in source_parts.items() for p in r['requests']}
    guard(len(rows)==len(req['parts'])==src['request_parts']==sum(len(v['requests']) for v in source_parts.values())
          and rows.keys()==association.keys() and len(source_parts)==len(src['parts']),'请求与部位未一一对应。')
    identities={}
    mesh=set()
    methods=Counter()
    for pid,p in rows.items():
        k=association[pid]
        guard(p['source_part']==k and p['protected']==source_parts[k]['protected'],'部位或保护归属不符。')
        data=[p['source_uid'],p['owner_id'],p['source_digest']]
        guard(identities.setdefault(k,data)==data,'同一部件有两种身份。')
        if p['kind']=='mesh':
            guard(sha(scoped(source/p['glb'],(source,)))==p['glb_sha256'],'输入网格摘要不符。')
            mesh.add(pid)
        methods[p['kind']]+=1
    guard(len({i[0] for i in identities.values()})==len(identities),'重复使用部位身份。')
    per={k:v for k,v in res['counts'].items() if k not in ('pieces','source_parts','input_triangles')}
    guard(len(rb['records'])==len(res['mapping'])==per['decorations'],'装饰数量与 GIA 映射有出入。')
    data=defaultdict(list)
    owners=Counter();hosts=Counter();part_count=Counter();paint=defaultdict(set)
    mesh_faces=Counter()
    direct=Counter();ids=set()
    for row,m in zip(rb['records'],res['mapping']):
        p=rows[row['part_id']]
        k=p['source_part']
        guard(all(row[t]==m[t] for t in ('owner_id','part_id','gia_id','host_id'))
              and p['owner_id']==row['owner_id'] and p['protected']==row['protected']
              and p['collision']==row['collision']=={'is_active':False,'penetrable':False},
              '归属、锁定或碰撞记录错误。')
        guard(row['gia_id'] not in ids and row['host_id'] is not None,'重复装饰编号或未分组。')
        ids.add(row['gia_id'])
        hosts[row['host_id']]+=1
        owners[row['owner_id'].split(':',1)[1]]+=1
        if row['part_id'] in mesh:mesh_faces[(row['part_id'],row['face'])]+=1
        else:direct[k]+=1
        paint[k].add('#'+format(row['appearance']['color_rgb'],'06X'))
        part_count[k]+=1
        # 包体重新分组会改变装饰编号。比较真实世界矩阵、部件归属、碰撞和外观。
        payload={t:row[t] for t in ('owner_id','prefab_id','world_matrix','appearance','collision','protected')}
        data[k].append(hashlib.sha256(canon(payload)).digest())
    guard(all(c=={source_parts[k]['color']} for k,c in paint.items()),'表面颜色与源部件不一致。')
    fingerprints={k:hashlib.sha256(b''.join(sorted(v))).hexdigest() for k,v in data.items()}
    guard(list(hosts.values())==per['per_host'] and max(hosts.values())<=req['max_per_host'] and
          len(hosts)==per['hosts'] and len(hosts)+len(ids)==per['records'] and set(data)==source_parts.keys(),
          '分组、总记录数或源件计数不符。')
    guard(set(mesh_faces.values())<={1,2} and len(mesh_faces)==res['counts']['input_triangles'] and
          sum(mesh_faces.values())+sum(direct.values())==len(ids),'三角片或基础件计数不符。')
    reductions={k:p['reduction'] for k,p in source_parts.items() if 'reduction' in p}
    for k,v in reductions.items():
        guard(v['total_model_estimate']==part_count[k],'实际减件和输入的几何计数不同。')
    def sumat(key):return sum(x[key] for x in reductions.values())
    folded=sum(len(p['patches']) for p in reductions.values())
    collapse=sum(len(p['collapsed']) for p in reductions.values())
    moved=sum(len(p['adjusted']) for p in reductions.values())
    info=dict(name=name,source=str(source.relative_to(ROOT)),package=str(package.relative_to(ROOT)),
        source_blend_parts=src['source_parts'],included_source_parts=len(source_parts),
        omitted_source_parts=len(src.get('omitted',[])),evaluated_triangles=src['input_triangles'],
        included_triangles=sum(x['input_triangles'] for x in src['parts']),request_rows=len(rows),
        mesh_request_rows=len(mesh),simple_request_rows=methods['primitive'],native_request_rows=methods['native'],
        submitted_triangles=len(mesh_faces),one_piece_triangles=sum(n==1 for n in mesh_faces.values()),
        two_piece_triangles=sum(n==2 for n in mesh_faces.values()),simple_pieces=sum(direct.values()),
        split_pieces=sum(mesh_faces.values()),template_count=0,texture_splits=0,extra_size_splits=0,
        request_sha256=res['request_sha256'],gia_sha256=res['sha256']['candidate.gia'],
        lod=src['lod'],drop_cm=src['drop_cm'],digest=req['live_digest'],revision=req['revision'],
        by_owner=dict(owners),by_source=dict(part_count),in_game_verified=False,
        interior_collapses=collapse,triangle_savings=collapse*2,snapped_points=moved,
        replaced_rim_triangles=2*folded,added_narrow_plates=folded,
        rim_gain=sumat('prior_strip_pieces')-folded,patch_gain=sumat('pieces_before')-sumat('pieces_after'),
        internal_bound_mm=max((p['max_change_mm_bound'] for p in reductions.values()),default=0.),
        inner_rim_offset_mm=max((p['strip_offset_mm'] for p in reductions.values()),default=0.),
        inner_rim_normal_mm=max((p['strip_normal_mm'] for p in reductions.values()),default=0.),
        **per)
    guard(info['included_source_parts']+info['omitted_source_parts']==info['source_blend_parts'],'源件归属有遗漏。')
    return info,fingerprints,identities


def changed(a,b):
    guard(all(a[2][k][:2]==b[2][k][:2] for k in a[2].keys()&b[2].keys()),'身份已改变，不能比较。')
    return {k for k in a[1].keys()|b[1].keys() if a[1].get(k)!=b[1].get(k)}


def totals(records):
    results={}
    for lod,label in CAT.items():
        orig,closed,light=(records[k] for k in (ORIG[lod],'关窗'+label,'精简'+label))
        A,B,C=(r[0] for r in (orig,closed,light))
        guard(A['lod']==B['lod']==C['lod']==lod and A['drop_cm']==B['drop_cm']==C['drop_cm']==0.
              and B['digest']==C['digest'],'对照基准不一致。')
        first=changed(orig,closed)
        removed={k for k,v in orig[2].items() if v[1].split(':',1)[1] in CABIN}
        added={'carB:'+k for k in (*SIDE,*BAFFLES)}
        guard(first==removed|added and len(removed)==42 and not (closed[1].keys()&removed),
              '关窗波及其他部件。'+str(first^removed^added))
        interior={k:A['by_owner'][k] for k in ('seat','steer','inside')}
        n=sum(interior.values())
        glass=B['by_owner']['window'];baffle=B['by_owner']['screen']
        guard(n-glass-baffle==A['decorations']-B['decorations'],'关窗账差。')
        second=changed(closed,light)
        guard(len(second)==9 and all(light[2][k][1].split(':',1)[1] in OUTER for k in second)
              and closed[2]==light[2],'外部减件影响了未处理部件或活稿。')
        separate={k:B['by_owner'][k]-C['by_owner'][k] for k in ('arch','shell','bonnet')}
        net=sum(separate.values())
        guard(all(x>0 for x in separate.values()) and net==B['decorations']-C['decorations']==
              C['rim_gain']+C['patch_gain'],'外壳分组计数有出入。')
        results[label]={'三组内饰':interior,'移除合计':n,'新增玻璃':glass,'新增遮挡':baffle,
                '关窗净省':n-glass-baffle,'关窗组合变化':B['hosts']-A['hosts'],'外壳另省':separate,
                '外壳共省':net,'外壳组合变化':C['hosts']-B['hosts'],'相对同档总共省':A['decorations']-C['decorations'],
                '外壳实际变动部件':sorted(second),'关窗前后原样保留':len(orig[1])-len(removed),
                '精简前后原样保留':len(closed[1])-len(second)}
    normal=records['精简省件']
    roof=records['细顶省件']
    press=records['压顶省件']
    guard(changed(normal,roof)=={'carB:roof.skin'} and normal[2]==roof[2],'精细车顶替代影响其他部件。')
    delta=changed(normal,press)
    guard(all(k.split(':')[1].split('.')[0] in {'post','roof','window','glass'} for k in delta)
          and all('carB:'+k in delta for k in (*WINDS,*SIDE)),'压顶的分件变化不符。')
    results['只换细顶']={'净增件':roof[0]['decorations']-normal[0]['decorations'],
              '新增组合':roof[0]['hosts']-normal[0]['hosts'],'活稿未变':normal[0]['digest']==roof[0]['digest'],
              '原样保留部件':len(normal[1])-1}
    results['压顶重接']={'压低厘米':press[0]['drop_cm'],'受影响部件':sorted(delta),
              '净增件':press[0]['decorations']-normal[0]['decorations'],'新增组合':press[0]['hosts']-normal[0]['hosts']}
    return {'schema':'stage4.car.ledger.v1','in_game_verified':False,
            'packages':{k:e[0] for k,e in records.items()},'comparisons':results}
