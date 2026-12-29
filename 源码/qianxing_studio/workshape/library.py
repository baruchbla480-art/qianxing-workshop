"""按版本合并本地目录和筛选候选，模型文件仍由各自的 Catalog 读。"""
from functools import lru_cache
import hashlib
import re,os

import numpy as np

from ..assets.catalog import Catalog


def _valid_id(value):
    if type(value) is not int or not 0 < value <= 0xffffffff:
        raise ValueError('模板编号需为 1 到 4294967295 之间的整数')
    return value


class _Merged(Catalog):
    """以原始文件作为来源，不通过可能重复的编号反查目录。"""
    def __init__(self, catalogs, overrides, pins=None):
        from pathlib import Path
        import json
        from collections import defaultdict
        if not catalogs:raise ValueError('至少指定一个本机目录')
        self.available=any(c.available for c in catalogs)
        self.root=self.install_root=catalogs[0].root
        self.schema=catalogs[0].schema
        self.game_version=catalogs[0].game_version
        self.assets,self.by_id,self.by_template,self.origins=[],{},{},{}
        self.conflicts,self.ambiguous,self.stale={},set(),[]
        self.offline={}
        self.bindings=dict(overrides or {})
        raw, by_id, names = {},defaultdict(list),defaultdict(list)
        actual={a['templateId'] for c in catalogs for a in c.assets if a.get('glb')}
        builtins=set()
        for cat in catalogs:
            version=str(cat.game_version or '未知')
            models_dir=cat.root/'models'
            model_names=None
            if models_dir.is_dir() and models_dir.resolve().is_relative_to(cat.root):
                with os.scandir(models_dir) as entries:
                    model_names={e.name for e in entries if e.is_file(follow_symlinks=False)}
            for original in cat.assets:
                ident=str(original['id'])
                name,tid=original['internalName'],original['templateId']
                if tid is not None:_valid_id(tid)
                glb=original.get('glb')
                if original.get('primitive') and not glb:
                    if tid in actual or tid in builtins:continue
                    builtins.add(tid)
                digest=original.get('sha256')
                p,exists=None,False
                if glb:
                    if model_names is not None and glb.startswith('models/') and glb[7:] in model_names and glb.lower().endswith('.glb'):
                        p,exists=models_dir/glb[7:],True
                    else:
                        p=_local(cat.root,glb,{'.glb'})
                        exists=p.is_file()
                    if exists and (not digest or cat is not catalogs[0] and not isinstance(cat,_Merged)):
                        actual_digest=hashlib.sha256(p.read_bytes()).hexdigest()
                        if digest and actual_digest!=digest:
                            raise ValueError(f'{p.name} 和目录记录不一致，请先更新目录')
                        digest=actual_digest
                digest=digest or str(p or name)
                key=(version,name,tid,digest)
                src=dict(root=str(cat.root), version=version, id=ident,file=glb)
                if key in raw:
                    item=raw[key]
                    if src not in item['sources']:item['sources'].append(src)
                    if item.get('missing') and p and exists:
                        item.update(glb=glb,missing=False)
                        item['_root']=cat.root
                    continue
                item=dict(original,version=version,sources=[src],_root=cat.root,
                          originalTemplate=tid,missing=bool(p and not exists))
                if glb:item['sha256']=digest
                item['identity']=hashlib.sha256(repr(key).encode()).hexdigest()
                raw[key]=item
                by_id[ident].append(item)
                names[item['name']].append(item)
        models=defaultdict(set)
        pinned={identity:key for key,identity in (pins or {}).items() if key in self.bindings and identity}
        used=set()
        for key,item in raw.items():
            ident=item['id']
            # 保留首选库稳定 ID，其他来源使用内容标识。相同目录有重号时各自都带后缀。
            peers=by_id[ident]
            primary=[a for a in peers if a['sources'][0]['root']==str(self.root)]
            if len(peers)>1 and (len(primary)!=1 or item is not primary[0]):
                ident=f"{ident}@{item['identity'][:12]}"
            if ident in self.origins:raise ValueError('重复模型标识 '+ident)
            item['id']=ident
            dims=item.get('dimensions')
            if not isinstance(dims,(list,tuple)) or len(dims)!=3 or any(
                 type(x) not in (float,int) or x<0 or not np.isfinite(x) for x in dims) or not max(dims):
                item.update(dimensions=None,sizeUnknown=True)
            binding=pinned.get(item['identity'])
            if binding is None and ident in self.bindings:
                if pins and ident in pins:item['bindingStale']=True
                else:binding=ident
            if binding is not None:
                tid=_valid_id(self.bindings[binding])
                if item.get('primitive') and tid!=item['originalTemplate']:
                    raise ValueError('基础体使用底座固定规格，不能改变模板号')
                item.update(templateId=tid,userBinding=True,bindingKey=binding)
                used.add(binding)
            tid=item['templateId']
            if tid:models[tid].add(key[3])
            self.origins[ident]=item.pop('_root')
            self.assets.append(item)
            self.by_id[ident]=item
        same_file=defaultdict(list)
        for a in self.assets:
            if a.get('glb') and a.get('sha256') and not a.get('missing'):
                same_file[a['sha256']].append(a['id'])
        for a in self.assets:
            related=same_file.get(a.get('sha256'),())
            if len(related)>1:a['sameFileIds']=[i for i in related if i!=a['id']]
            tid=a['templateId']
            other=self.by_id.get(str(tid))
            if tid and (len(models[tid])>1 or (other is not None and other['templateId']!=tid)):
                self.conflicts.setdefault(tid,[]).append(a['id'])
        aliases=defaultdict(list)
        for a in self.assets:
            tid=a['templateId']
            if tid in self.conflicts:a.update(conflict=tid,templateId=None)
            elif tid:
                if tid not in self.by_template or self.by_template[tid]['missing']:
                    self.by_template[tid]=a
            a['exportable']=bool(a['templateId'] and not a['missing'])
            a['sameNameCount']=len(names[a['name']])
            for alias in (a['internalName'],*(str(x['id']) for x in a.get('aliases',()))):
                aliases[alias].append(a)
        for alias,items in aliases.items():
            if alias in self.by_id:continue
            if len({x['identity'] for x in items})==1:self.by_id[alias]=items[0]
            else:self.ambiguous.add(alias)
        for tid,keys in self.conflicts.items():
            self.by_id.setdefault(str(tid),dict(id=str(tid),templateId=None,conflict=tid,
                                               candidates=keys,exportable=False))
        self.stale.extend(sorted(set(self.bindings)-used))
        root=Path(__file__).resolve().parents[1]
        ref=root/'reference_library/千星MCP/src/scene'
        reference=json.loads((ref/'asset-catalog.json').read_bytes())
        self.references={str(a['id']):a for a in reference['assets']}
        # 千星 MCP src/scene/assets.mjs (MIT) 历史观察值，只作出处说明，实际贴地按模型求交。
        stands={'20002055':.25,'20002056':.25,'10005015':.47}
        presets=json.loads((ref/'preset-status.json').read_bytes())['assets']
        seeds=json.loads((ref/'monster-seeds.json').read_bytes())['monsters']
        for key,row in self.references.items():
            if key in stands:row['standsAt']=stands[key]
            if key in presets:row['presetStatus']=presets[key]
            if row.get('catalogOnly'):row['placementStatus']='candidate-only' if key in seeds else 'unverified'
        self.bounds=json.loads((root/'workart/library/疯狂世界/data/measured_bounds_seed.json').read_bytes())

    def public(self,a):
        row=super().public(a)
        tid=str(a.get('originalTemplate'))
        if tid in self.references:row['catalogReference']=self.references[tid]
        return row

    def _path(self,ident,field,suffixes):
        row=self.by_id.get(str(ident))
        if row is None or not row.get(field):raise FileNotFoundError('缺少本机文件 '+str(ident))
        p=_local(self.origins[row['id']],row[field],suffixes)
        if not p.is_file():raise FileNotFoundError('缺少本机文件 '+p.name)
        return p

    def model_path(self,ident):
        return self._path(ident,'glb',{'.glb'})

    def thumb_path(self,ident):
        try:return self._path(ident,'thumb',{'.webp','.png','.jpg','.jpeg'})
        except FileNotFoundError:
            from ..assets.photos import fallback
            return fallback(self,self.by_id.get(str(ident),{}))

    def bind(self, ident, tid):
        raise ValueError('多库编号需另存个人覆盖表后重新汇总')


def _local(root,rel,suffixes):
    from pathlib import Path
    if (not isinstance(rel,str) or not rel or Path(rel).anchor or ':' in rel or '..' in Path(rel).parts
        or Path(rel).suffix.lower() not in suffixes):
        raise ValueError('素材必须使用库内的相对路径')
    p=(root/rel).resolve()
    if not p.is_relative_to(root) or any(k.casefold() in {'.git','$recycle.bin','_清理工作',
        'beyond_local_save_level','external_lua_file','beyond_local_import','导入目录'} for k in p.parts):
        raise ValueError('素材路径越界')
    return p


def merge_catalogs(catalogs, overrides=None, pins=None):
    return _Merged(list(catalogs), overrides, pins)


def _pixels(image):
    p = np.asarray(image)
    if p.ndim != 3 or p.shape[-1] not in (3,4) or min(p.shape[:2]) < 1 or p.dtype.kind not in 'iuf':
        raise ValueError('图片应为 H×W×RGB 或 RGBA 像素')
    if p.dtype.kind in 'iu':
        p = p.astype(np.float32)/255.
    if not np.isfinite(p).all():
        raise ValueError('图片包含无效数值')
    return np.clip(p, 0., 1.)


def _feature(pixels):
    p = np.asarray(pixels)
    h,w = p.shape[:2]
    p = _pixels(p[::max(1,h//96), ::max(1,w//96)])
    visible = p[:,:,3] > .25 if p.shape[2] == 4 else np.ones(p.shape[:2], bool)
    rgb = p[:,:,:3]
    if visible.all():
        border = np.vstack([rgb[0], rgb[-1], rgb[:,0], rgb[:,-1]])
        bg = np.median(border, axis=0)
        diff = np.max(np.abs(rgb-bg), axis=2) > .09
        if diff.mean() > .04 and np.mean(np.max(abs(border-bg), axis=1) < .09) >= .65:
            visible = diff
    y,x = np.where(visible)
    if not len(x):
        raise ValueError('图片没有可见内容')
    ww, hh = int(np.ptp(x))+1, int(np.ptp(y))+1
    cells = ((y-y.min())*8//hh)*8 + ((x-x.min())*8//ww)
    profile = np.minimum(1, np.bincount(cells, minlength=64)*64/(hh*ww))
    colors = rgb[visible]
    bins = np.minimum(3, (colors*4).astype(int)) @ [16,4,1]
    hist = np.bincount(bins, minlength=64)/len(bins)
    dominant = np.median(colors[bins == hist.argmax()],axis=0)
    # 轮廓相同而明暗结构不同的件，比较局部梯度方向。平滑光照不影响边线朝向。
    grey=rgb @ np.array([.2126,.7152,.0722])
    grey=np.where(visible,grey,.5)
    if min(grey.shape)>1:
        gy,gx=np.gradient(grey)
        strength=np.hypot(gx[y,x],gy[y,x])
        angle=(np.arctan2(gy[y,x],gx[y,x])/np.pi)%1
        patch=((y-y.min())*4//hh)*4+((x-x.min())*4//ww)
        edge=np.bincount(patch*8+np.minimum(7,(angle*8).astype(int)),weights=strength,minlength=128)
        edge=np.sqrt(edge/max(1.e-9,edge.sum()))
    else:edge=np.zeros(128)
    return hist, profile, np.log(ww/hh), dominant, edge


def _similar(a,b,*,shape_only=False):
    # 透明剪影以轮廓和边线为主，颜色仅占 30%。参考截图仍需看图复选。
    edge=float(a[4]@b[4]) if len(a)>4 and len(b)>4 and (a[4].any() or b[4].any()) else 1.
    shape=.30*(1-abs(a[1]-b[1]).mean())+.12*np.exp(-abs(a[2]-b[2]))+.28*edge
    if shape_only:return float(shape/.7)
    return float(shape+.23*np.minimum(a[0],b[0]).sum()+.07*(1-abs(a[3]-b[3]).mean()))


def _load(load, a):
    if load is None:
        return None
    try:
        return load(a)
    except (ValueError, OSError, RuntimeError, KeyError):
        return None


def _match(dims,target):
    # 与 ag_studio.catalog.search_by_geometry_similarity 同定义，原目录轴为 x、竖向、深。
    target=np.asarray(target,dtype=float)
    best=None
    for swap in (False,True):
        d=np.asarray(dims,dtype=float)[[2,0,1] if swap else [0,2,1]]
        delta=np.log(np.maximum(d,.0001)/np.maximum(target,.0001))
        ratio=float(np.abs(delta-np.roll(delta,1)).mean())
        size=float(abs(delta.mean()))
        if best is None or ratio<best['ratio_diff']-1e-12:
            best=dict(rotated_xy_90=swap,matched_size_xyz=d.tolist(),target_size_xyz=target.tolist(),
                      ratio_diff=ratio,volume_scale_diff=size,linear_scale_ratio=float(np.exp(delta.mean())),
                      score=float(.55*np.exp(-1.5*ratio)+.4*np.exp(-size)+.05))
    return best


@lru_cache(maxsize=1)
def _prefab_roles():
    """仅取疯狂世界原脚本的两个原始字典。资料中的命令不执行。"""
    import ast
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'workart/library/疯狂世界/scripts/search_prefabs.py'
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    lookup={node.targets[0].id:ast.literal_eval(node.value) for node in tree.body
            if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)
            and node.targets[0].id in ('ROLE_KEYWORDS','ART_ROLES')}
    return lookup['ROLE_KEYWORDS'],lookup['ART_ROLES']


def _prefab_filters(text):
    criteria={}
    rest=[]
    for word in text.split():
        key,sep,value=word.partition('=')
        if not sep or key not in ('role','art-role','any','category','id','min-width','max-width','min-height','max-height'):
            rest.append(word)
            continue
        if not value or key in criteria:raise ValueError('筛选项空白或重复 '+key)
        if key in ('role','art-role'):
            allowed=_prefab_roles()[int(key=='art-role')]
            if value not in allowed:raise ValueError(key+' 可选 '+'、'.join(allowed))
        elif key.startswith(('min-','max-')):
            value=float(value)
            if not 0<=value<1.e10:raise ValueError('请检查筛选尺寸 '+key)
        elif key=='id' and not value.isdecimal():raise ValueError('原编号必须是数字')
        elif key=='any' and not all(value.split('|')):raise ValueError('并列查询用 | 分隔非空词')
        criteria[key]=value
    for name in ('width','height'):
        if criteria.get('min-'+name,0)>criteria.get('max-'+name,float('inf')):
            raise ValueError('筛选尺寸下限超过上限')
    return criteria,' '.join(rest)


def _prefab_match(a,filters):
    tid=a.get('originalTemplate')
    blob=' '.join((str(tid or ''),a['name'],a['category'],*a.get('tags',()))).casefold()
    if 'id' in filters and str(tid)!=filters['id']:return False
    if 'category' in filters and filters['category'].casefold() not in a['category'].casefold():return False
    if 'art-role' in filters and tid not in _prefab_roles()[1][filters['art-role']]:return False
    if 'role' in filters and not any(term in blob for term in _prefab_roles()[0][filters['role']]):return False
    if 'any' in filters and not any(term in blob for term in filters['any'].casefold().split('|')):return False
    for dim in ('width','height'):
        low,high='min-'+dim,'max-'+dim
        if low not in filters and high not in filters:continue
        dims=a.get('dimensions')
        if not dims or a.get('sizeUnknown'):return False
        # 原 search_prefabs.parse_bounds 以毫米显示值筛选，消除 GLB 浮点误差。
        value=round(max(dims[0],dims[2]) if dim=='width' else dims[1],3)
        if not filters.get(low,0)<=value<=filters.get(high,float('inf')):return False
    return True


def search(catalog, query='', *, image=None, load=None, category='', style='', ready=False,
           min_size=None, max_size=None, color=None, limit=30, offset=0, scan=None,
           exclude_primitives=False, favorites=None, version=None, sort='relevance',
           status='all',target_size=None,max_ratio_diff=None,recent=None,similar_to=None,
           feature=None,progress=None,shape_class=None,measure=None,region='',use='',keyword='',shortlist=None,
           view_features=None,strict=True):
    """先依底座中文索引过滤，再按所给图片或颜色排序。缺图的结果保留并标未知。"""
    if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
        raise ValueError('每页 1 到 500 项，偏移从零起')
    if scan is not None and (type(scan) is not int or not 1 <= scan <= 50000):
        raise ValueError('图片初筛次数需为 1 到 50000')
    if color is not None:
        if not isinstance(color,str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
            raise ValueError('主色需写成 #RRGGBB')
        color = np.array(list(bytes.fromhex(color[1:])))/255.
    if status not in ('all','ready','missing','conflict','bound','file_missing'):
        raise ValueError('未识别的素材状态')
    if sort not in ('name','size_desc','size_asc','relevance'):raise ValueError('未识别的排序方式')
    if any(type(x) is not bool for x in (ready,exclude_primitives,strict)):raise ValueError('筛选开关须为布尔值')
    if any(v is not None and (type(v) not in (float,int) or not np.isfinite(v) or v<0)
           for v in (min_size,max_size,max_ratio_diff)) or (min_size is not None and max_size is not None and min_size>max_size):
        raise ValueError('尺寸上下限或比例误差无效')
    if similar_to is not None:
        ref=catalog.by_id.get(str(similar_to))
        if not ref or not ref.get('dimensions'):raise ValueError('找不到用于比较尺寸的模型')
        target_size=[ref['dimensions'][k] for k in (0,2,1)]
    if target_size is not None:
        if np.shape(target_size)!=(3,) or any(type(x) not in (float,int) or not 0<x<1e10 for x in target_size):
            raise ValueError('参照尺寸为三个正数，依次是宽、深、高')
    if max_ratio_diff is not None and target_size is None:raise ValueError('请同时给出参照尺寸')
    target = _feature(image) if image is not None else None
    visual = target is not None or color is not None
    if visual and load is None:
        raise ValueError('请提供本机缩略图读取器')
    keep = None if favorites is None else set(map(str,favorites))
    rank = None if recent is None else {str(k):i for i,k in enumerate(recent)}
    filters=(region,use,keyword)
    if not all(isinstance(s,str) for s in filters):raise ValueError('地区、用途和关键词须为文字')
    prefab,keyword=_prefab_filters(keyword)
    filters=(region,use,keyword)
    order=None
    if shortlist is not None:
        if not isinstance(shortlist,list) or not 1<=len(shortlist)<=36 or not all(isinstance(s,str) and s for s in shortlist):
            raise ValueError('复看时请按顺序给出 1 至 36 个素材 id 或 identity')
        identities={a['identity']:a['id'] for a in catalog.assets}
        order={}
        for key in shortlist:
            uid=identities.get(key,key)
            if uid not in catalog.by_id or catalog.by_id[uid]['id']!=uid or not catalog.by_id[uid].get('identity'):
                raise ValueError('候选已变化或不在当前目录，请重新搜索 '+key)
            if uid in order:raise ValueError('同一素材在复看清单中重复 '+uid)
            order[uid]=len(order)
    terms=[part.casefold() for part in re.split(r'[\s,，]+',str(query)) if part]
    rows = []
    idx = 0
    while True:
        page = catalog.search_page(query=query, category=category, ready=ready, style=style,
                                   limit=500, offset=idx, exclude_primitives=exclude_primitives,
                                   sort=sort,**({} if strict else dict(strict=False)))
        for a in page['assets']:
            if order is not None and a['id'] not in order:continue
            if prefab:
                if not _prefab_match(a,prefab):continue
                a['prefabFilters']=prefab
            if any(filters):
                desc=a.get('desc','')
                region_text=' '.join((a['name'],desc,a['internalName'],*a.get('tags',())))
                uses=' '.join((*a.get('uses',()),*a.get('usageScenarios',()),
                              *re.findall(r'(?:适合|适于|用于|可作|可供|用作|作为|适用|可用)([^。；]*)',desc)))
                keywords=' '.join((a['name'],desc,a['category'],*a.get('tags',()),*a.get('keywords',())))
                if not all(all(word in field.casefold() for word in f.casefold().split())
                           for f,field in zip(filters,(region_text,uses,keywords))):continue
                a['filterMatches']={k:v for k,v in zip(('地区','用途','关键词'),filters) if v}
            if version and str(a.get('version', catalog.game_version)) != str(version):
                continue
            if keep is not None and a['id'] not in keep:
                continue
            if rank is not None and a['id'] not in rank:continue
            if status=='ready' and not a['exportable']:continue
            if status=='bound' and not a.get('userBinding'):continue
            if status=='missing' and (a.get('templateId') or a.get('conflict')):continue
            if status=='file_missing' and not a.get('missing'):continue
            if status=='conflict' and not a.get('conflict'):continue
            dims = a.get('dimensions')
            if not dims or any(x is None or x < 0 for x in dims) or not max(dims):
                a['sizeUnknown'] = True
            elif ((min_size is not None and max(dims)<float(min_size)) or
                  (max_size is not None and max(dims)>float(max_size))):
                continue
            if target_size is not None and not a.get('sizeUnknown'):
                a['geometry_match']=_match(dims,target_size)
                if max_ratio_diff is not None and a['geometry_match']['ratio_diff']>max_ratio_diff:continue
            if shape_class:
                if not measure:raise ValueError('按轮廓筛选需要实测入口')
                if progress:progress(idx+len(rows),page['totalMatched'])
                try:a['shape_class']=measure(a)['shape_class']
                except (ValueError,OSError):a['shapeUnknown']=True
                else:
                    if a['shape_class']!=shape_class:continue
            rows.append(a)
        idx += len(page['assets'])
        if not page['assets'] or idx >= page['totalMatched']:
            break
    measured = attempted = 0
    if rank is not None:rows.sort(key=lambda a:rank[a['id']])
    if target_size is not None:rows.sort(key=lambda a:-a.get('geometry_match',{}).get('score',-1.))
    if visual:
        for a in rows:
            if scan is not None and attempted >= scan:
                a['imageUnknown'] = True
                continue
            attempted += 1
            if progress:progress(attempted,len(rows))
            try:
                if feature:feat=feature(a)
                else:
                    p = _load(load,a)
                    feat = _feature(p) if p is not None else None
            except (ValueError,OSError,RuntimeError,KeyError):
                feat = None
            components={}
            colored=feat is not None and not a.get('colorUnknown')
            if target is not None:
                best=_similar(feat,target,shape_only=not colored) if feat is not None else -1.
                winner=None
                if view_features:
                    # 保留原四角度灰模与原图颜色组合，也让实际纹理参与新角度评分。
                    color_term=best-.7*_similar(feat,target,shape_only=True) if colored else 0.
                    try:
                        for angle,p,*source in view_features(a):
                            candidate=_feature(p)
                            actual=bool(source and source[0])
                            if actual:
                                quality=_similar(candidate,target)
                            else:
                                quality=_similar(candidate,target,shape_only=True)*(.7 if colored else 1.)+color_term
                            if quality>best:
                                best=quality
                                a['bestView']=list(angle)
                                winner=candidate,actual
                    except (ValueError,OSError,RuntimeError,KeyError) as exc:
                        a['viewWarning']=str(exc)
                    if winner is not None:
                        if winner[1]:
                            feat=winner[0]
                            colored=True
                            a.pop('colorUnknown',None)
                            a['featureSource']='实物角度贴图估色'
                        elif feat is None:
                            feat=winner[0]
                            a['colorUnknown']=True
                            a['featureSource']='实物角度，仅看形状'
                if best>=0:components['轮廓及配色' if colored else '轮廓']=min(1.,best)
            if color is not None and colored:
                components['主色']=1-float(np.mean(np.abs(feat[3]-color)))
            if colored:a['dominant'] = '#'+bytes(np.rint(feat[3]*255).astype('uint8')).hex().upper()
            if not components:
                a['imageUnknown']=True
                continue
            if a.get('geometry_match'):components['尺寸']=a['geometry_match']['score']
            a['scoreParts']={k:round(v,6) for k,v in components.items()}
            a['similarity'] = round(sum(components.values())/len(components),6)
            measured += 1
        # 名称直中时保留词义，不能让一大块同色背景把无关物件排到前面。
        for row in rows:
            if terms and target is not None:
                score=sum(word in row['name'].casefold() or word==row['id'].casefold() for word in terms)/len(terms)
                row['nameMatch']=round(score,6)
                row['rankScore']=round(.62*row.get('similarity',0.)+.38*score,6) if 'similarity' in row else -1.
            else:row['rankScore']=row.get('similarity',-1.)
        rows.sort(key=lambda x:-x['rankScore'])
    if not strict:rows.sort(key=lambda a:len(a.get('missingWords',())))
    if order is not None:rows.sort(key=lambda a:order[a['id']])
    for i, row in enumerate(rows,1):
        row['number'] = i
    return dict(assets=rows[offset:offset+limit], totalMatched=len(rows), limit=limit, offset=offset,
                strict=strict, fullMatches=sum(not a.get('missingWords') for a in rows),
                scanned=attempted, compared=measured,didYouMean=page.get('didYouMean',[]),
                method='按所选顺序复看' if order is not None else
                       (('多角度轮廓与配色初筛' if view_features else '按名称、结构边线、轮廓与配色初筛') if target is not None else
                        ('按主色初筛' if color is not None else '本机中文索引')))


_DIGITS = ('75557','26227','71747','71717','55711','74717','74757','71111','75757','75717','00700')


@lru_cache(256)
def _label(s, scale):
    columns = []
    for c in str(s):
        rows = _DIGITS[int(c) if c.isdecimal() else 10]
        columns.append(np.array([[bool(int(row)&bit) for bit in (4,2,1,0)] for row in rows]))
    return np.concatenate(columns, axis=1).repeat(scale,0).repeat(scale,1)


def _ink(tile, s, x, y, color, scale):
    mask = _label(s, scale)
    tile[y:y+len(mask), x:x+mask.shape[1], :3][mask] = color


def silhouette(vertices, size=144):
    """缺缩略图时按实测模型顶点绘制斜视点云，明确只表示形状。"""
    if type(size) is not int or not 24 <= size <= 512:
        raise ValueError('模型轮廓尺寸超过范围')
    v = np.asarray(vertices, dtype=float)
    if v.ndim != 2 or v.shape[1] != 3 or not len(v) or not np.isfinite(v).all():
        raise ValueError('模型顶点有误')
    xy = v @ np.array([[.8,-.25],[.6,.33],[0,.91]])
    xy = xy-xy.min(0)
    span = xy.max(0)
    pix = np.rint((xy-span*.5)*(size-6)/max(1e-6,max(span))+(size-1)*.5).astype(int)
    x,y = pix.T
    result = np.zeros((size,size,4), np.float32)
    for i in (-1,0,1):
        for j in (-1,0,1):
            result[y+i,x+j] = [.65,.72,.77,1]
    return result


def sheet(assets, load, *, columns=6, tile=176):
    """返回 Blender 像素顺序的 RGBA。上方为搜索序号，下方为模板号。缺图用破折号。"""
    if not assets or len(assets)>36 or type(columns) is not int or not 1<=columns<=12:
        raise ValueError('每张拼图需 1 到 36 项，列数为 1 到 12')
    if type(tile) is not int or not 112 <= tile <= 320:
        raise ValueError('单格宽度应在 112 到 320 像素')
    columns = min(columns,len(assets))
    nr = (len(assets)+columns-1)//columns
    out = np.ones((nr*tile, columns*tile, 4), np.float32)
    out[:,:,:3] = [.06,.07,.09]
    for i,a in enumerate(assets):
        y, x = divmod(i,columns)
        card = out[y*tile+2:(y+1)*tile-2,x*tile+2:(x+1)*tile-2]
        card[:,:,:3] = [.16,.18,.21]
        image = _load(load, a)
        if image is not None:
            p = _pixels(image)[::-1]
            h,w = p.shape[:2]
            factor = min((tile-16)/w,(tile-48)/h)
            dw,dh = max(1,int(w*factor)),max(1,int(h*factor))
            p = p[np.arange(dh)*h//dh][:,np.arange(dw)*w//dw]
            x0 = (len(card)-dw)//2
            y0 = (len(card)-dh)//2
            crop = card[y0:y0+dh,x0:x0+dw,:3]
            alpha = p[:,:,3:] if p.shape[2]==4 else 1.
            crop[:] = p[:,:,:3]*alpha + crop*(1-alpha)
        else:
            _ink(card,'-',len(card)//2-9,len(card)//2-15,[.5,.5,.5],6)
        n = str(a.get('number',i+1))
        _ink(card,n,6,4,[1.,.82,.38],min(3,max(1,(len(card)-8)//(4*len(n)))))
        label = str(a.get('templateId') or a.get('conflict') or '-')
        ink = [.82,.9,1.] if a.get('templateId') else [1.,.44,.33]
        _ink(card,label,6,len(card)-16,ink,2)
    return np.ascontiguousarray(out[::-1])
