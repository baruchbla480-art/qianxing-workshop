"""同机位网页。只嵌入实际 Blender 求值网格和从各个 GIA 解出的世界几何。离线只读。"""
from __future__ import annotations
from collections import defaultdict
import base64,gzip,gc,json
import bpy
import numpy as np
from stage3_car import identity,edit,reconstruct,live_compare
from . import glazing
from .paths import *

def page(data):
    doc=(SRC/'page.html').read_text('utf8')
    shader=(SRC.parent/'stage3_car'/'shaders.js').read_text('utf8')
    # 近景旋转以车窗、前盖、轮眉为中心。几何仍共用同一坐标系。
    old='vec4 project(vec3 p){vec3 v=eye*(p-vec3(0.,0.,.765));'
    guard(shader.count(old)==1,'转车视图投影已变，停止套用近景机位。')
    shader=shader.replace(old,'uniform vec3 focus;\nvec4 project(vec3 p){vec3 v=eye*(p-focus);')
    js=(SRC/'viewer.js').read_text('utf8')
    contents={'STUDIO':shader,'BEHAVIOUR':js,
              'CAR_DATA':canon(data).decode('utf8').replace('</','<\\/').replace('\u2028','\\u2028').replace('\u2029','\\u2029')}
    for k,s in contents.items():
        slot='/*__'+k+'__*/'
        guard(doc.count(slot)==1,'网页模板缺少 '+k)
        doc=doc.replace(slot,s)
    return doc.encode('utf8')


class Bundle:
    def __init__(self,sc):
        items=glazing.car(sc)
        saved=identity.reference(sc,items['roof.skin'])
        self.header={k:saved[k] for k in ('schema','project_id','lineage_id','revision','digest')}
        spec=json.loads(sc['s3_spec'])
        self.axles=spec['axles']
        self.track=spec['track']+sc.get('_s3_track_carB',0.)/100
        self.center=np.array([0.,np.mean([items['wheel.'+k+'.tire'].matrix_world.translation.y
                              for k in ('fl','fr','rl','rr')]),0.])
        objects={identity.key(o):o for o in items.values()}
        self.parts=[]
        self.index={}
        for i,(k,o) in enumerate(sorted(objects.items())):
            self.parts.append({'part_id':k,'uid':o['s3_uid'],'owner_id':o['s3_owner'],
                'label':o.get('s3_label',o.name),'protected':o['s3_protected']})
            self.index[k]=i
        self.offsets={};self.raw=bytearray();self.views={}

    def _push(self,batches,idx,glass,rgb,spec,blob):
        digest=hashlib.sha256(blob).digest()
        if digest not in self.offsets:
            self.offsets[digest]=len(self.raw)//12
            self.raw.extend(blob)
        batches.append([idx,self.offsets[digest],len(blob)//12,list(rgb),list(spec),bool(glass)])

    def source(self,name,sc):
        items=glazing.car(sc)
        before=identity.snapshot(sc)
        guard(before['lineage_id']==self.header['lineage_id'],'不能混入其他改稿的部位。')
        miss=glazing.exclusions(sc)
        graph=bpy.context.evaluated_depsgraph_get()
        batches=[];present=[False]*len(self.parts)
        for k,o in sorted(items.items()):
            pid=identity.key(o)
            idx=self.index[pid]
            guard(o['s3_uid']==self.parts[idx]['uid'],'源件身份已改变。')
            if pid in miss:continue
            self._push(batches,idx,o.get('s3_finish')=='glass',*live_compare.mesh_source(o,graph,self.center))
            present[idx]=True
        guard(identity.snapshot(sc)==before,'制作网页时源件有变动。')
        self.views[name]=dict(batches=sorted(batches,key=lambda r:r[-1]),visible=present,
               digest=before['digest'],kind='source',closed=glazing.state(sc),drop=edit.height(items['roof.skin']))

    def readback(self,name,source,folder,*,expected=None,legacy=False):
        if legacy:
            guard((source,folder) in [(BASE/'转换请求'/n,OLD/n) for n in ORIG.values()],'不接收未知旧包。')
        for f in ('request.json','source.json'):scoped(source/f,(BASE,) if legacy else (WORK,DRAFT))
        for f in reconstruct.FILES:scoped(folder/f,(OLD,) if legacy else (DRAFT,PUBLIC,WORK))
        req=load(source/'request.json')
        if not legacy:
            guard(req['project_id']==self.header['project_id'] and req['lineage_id']==self.header['lineage_id']
                  and req['source_sha256']==sha(source/'source.json'),'候选与车稿错代或源表已变。')
        else:guard(req['live_digest']==BASE_DIGEST,'旧对照不再是原高车。')
        if expected is not None:guard(req['live_digest']==expected,'网页候选与当前活稿不是同一版。')
        output=load(folder/'result.json')
        guard(output['request_sha256']==sha(source/'request.json'),'包体不是由配套请求生成的。')
        del output
        decoded,meta,proof=reconstruct.read_package(folder)
        groups=defaultdict(list)
        for row in req['parts']:
            code=row['source_part'];i=self.index[code]
            guard(row['source_uid']==self.parts[i]['uid'] and
                  row['owner_id']=='carB:'+self.parts[i]['owner_id'],'候选部件来源错位。')
            groups[i].extend(decoded.pop(row['part_id']))
        guard(not decoded,'候选中有无来源的装饰。')
        batches=[];counts=[0]*len(self.parts)
        for i,pieces in sorted(groups.items()):
            for packed in live_compare.mesh_readback(pieces,self.center):
                self._push(batches,i,False,*packed)
            counts[i]=len(pieces)
        guard(sum(counts)==proof['counts']['pieces'],'网页与 GIA 的装饰数不一致。')
        source_data=load(source/'source.json')
        self.views[name]=dict(batches=batches,visible=[n>0 for n in counts],pieces=counts,
               digest=req['live_digest'],hash=proof['sha256']['candidate.gia'],kind='gia',
               closed=bool(req.get('static_glazing')),drop=source_data['drop_cm'],hosts=proof['counts']['hosts'])
        print('VIEW',name,sum(counts),proof['counts']['hosts'],len(self.raw),flush=True)
        del meta,groups,decoded,proof
        gc.collect()

    def publish(self,dest,topics,lod):
        guard(set(self.views)=={k for t in topics for v in t['levels'].values() for k in v['keys']},
              '网页有未关联的档位或缺了视图。')
        dest=scoped(dest,(PUBLIC,DRAFT,WORK),new=True)
        data=dict(schema='stage4.car.comparison.v1',selection=self.header,parts=self.parts,
                  in_game_verified=False,axles=self.axles,track=self.track,snapshots=self.views,topics=topics,
                  initialLevel=lod,length=len(self.raw),
                  blob=base64.b64encode(gzip.compress(self.raw,compresslevel=4,mtime=0)).decode('ascii'))
        content=page(data)
        tmp=write(dest.with_name('.viewer-'+uuid.uuid4().hex+'.tmp'),content)
        guard(sha(tmp)==hashlib.sha256(content).hexdigest(),'网页写入不完整。')
        scoped(dest,new=True);tmp.rename(dest)
        return dest


def pair(a,b,left,right,counts,detail,note=None):
    return {'keys':[a,b],'labels':[left,right],'counts':counts,'detail':detail,'note':note}


def readout(view):
    return f"{sum(view['pieces']):,} 件 · {view['hosts']} 组"


def scenarios(views,comparisons):
    results=[dict(title=title,levels={}) for title in
        ('透窗与关窗','关窗省内饰','外壳再减件','车稿与回读','均衡与省件','只换细车顶','压顶后重接')]
    for lod,label in CAT.items():
        base=ORIG[lod]
        closed='关窗'+label
        optimized='精简'+label
        c=comparisons[label]
        read=lambda k:readout(views[k])
        def add(i,*args):results[i]['levels'][lod]=pair(*args)
        add(0,'透窗稿','关窗稿','透窗 · 完整车稿','关窗 · 遮光车稿',
            f"{label}档　只关窗净省 {c['关窗净省']} 件，组合数不变",
            '点任一侧的零件看来源。选“更多机位”可贴近两侧窗和前后风挡。',
            '两边都用原高源稿。关窗时座舱收起，换回透窗即可恢复。')
        add(1,base,closed,'原高 · '+read(base),'关窗 · '+read(closed),
            f"省内饰 {c['移除合计']} 件，补侧窗 {c['新增玻璃']} 件和遮挡 {c['新增遮挡']} 件，净省 {c['关窗净省']} 件",
            '同档原高回读。原包前后风挡已用实色，两侧窗原先敞开。')
        add(2,closed,optimized,'关窗 · '+read(closed),'精简 · '+read(optimized),
            f"外壳另省 {c['外壳共省']} 件，少 {-c['外壳组合变化']} 组",
            '轮拱省 {arch} 件，翼子板和门板省 {shell} 件，前盖省 {bonnet} 件。试试轮口近景。'.format(**c['外壳另省']))
        add(3,'关窗稿',optimized,'关窗源稿',label+' · '+read(optimized),
            f"相对原高{label}档共省 {c['相对同档总共省']} 件",
            '左边是实际车稿，右边按文件重建。点击零件可查看它对应多少件装饰。')
    results[4]['levels']={lod:pair('精简均衡','精简省件','均衡 · '+read('精简均衡'),'省件 · '+read('精简省件'),
             '均衡和省件都是本轮精简后的原高车','在轮眉、轮罩、机盖和灯边近看差别。两档都保留银边和白顶。') for lod in CAT}
    fine=comparisons['只换细顶']
    results[5]['levels']['light']=pair('精简省件','细顶省件','省件 · '+read('精简省件'),'细顶 · '+read('细顶省件'),
        f"只换顶面多 {fine['净增件']:,} 件，多 {fine['新增组合']} 组",
        f"右边补回顶面细分和内侧，其余 {fine['原样保留部件']} 个部位不变。")
    results[6]['levels']['light']=pair('精简省件','压顶省件','原高 · '+read('精简省件'),'下压 8 厘米 · '+read('压顶省件'),
        '试压车顶 8 厘米，前后风挡、两侧车窗跟着重接','两侧都用省件回读。切到正侧看顶线，松开“按住看左边”可恢复对照。',
        '压顶只作试改，正式车稿保留原高。')
    return results


def current(sc,request,package,dest):
    """手改后只对照本次实物。调用方已经逐行核过活稿和请求。"""
    req=load(request)
    model=Bundle(sc)
    model.source('live',sc)
    model.readback('file',request.parent,package,expected=model.header['digest'])
    lod=req['lod']
    right=model.views['file']
    title='关窗' if glazing.state(sc) else '透窗'
    label='压低 '+str(right['drop'])+' 厘米' if right['drop'] else '原高'
    topics=[{'title':'本次车稿与回读','levels':{lod:pair('live','file',title+'车稿','实际文件回读',
             label+'　·　'+CAT[lod]+'档　·　'+readout(right),
             '在任一侧点选，查看这块装饰对应的源部位。'+('' if title=='关窗' else '前后风挡在回读中为实色。'))}}]
    guard(identity.snapshot(sc)['digest']==req['live_digest'],'制作期间活稿已变。')
    return model.publish(dest,topics,lod)
