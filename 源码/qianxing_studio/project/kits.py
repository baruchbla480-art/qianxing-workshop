"""整套手搭配方。设计阶段只产生已有 batch 动作，不接触场景或素材原件。"""
from copy import deepcopy
import math
import re
import numpy as np

from ..assets import native
from . import assembly, patch, proposals, transaction


def _name(r):
    value = r.get('name', '庭院')
    if not isinstance(value, str) or not value.strip() or len(value.strip().encode()) > 38:
        raise ValueError('请用 1 到 38 字节的套件名')
    return value.strip()


def _material(asset):
    # 不假设模型原点在中心，轴向来自工坊已换到 Blender 坐标的实物。
    points, _ = native.actual(asset)
    lo, hi = points.min(0), points.max(0)
    size = hi-lo
    if size.min() < 1.e-5 or size[1] >= min(size[0], size[2]):
        raise ValueError('请选择局部 X 为宽、Y 为厚、Z 为高的实体墙砖。其他方向请手搭后用整套登记')
    return (lo+hi)/2, size


def wall_plan(doc, r):
    """五种原型共用一条地面基线。直墙和门洞等宽，转角由两块整板正交对接。"""
    label = _name(r)
    style = r.get('style', 'plain')
    if style not in ('plain', 'ornate'):
        raise ValueError('style 选 plain 素墙或 ornate 菱花墙')
    for key in ('cap', 'skirting'):
        if key in r and type(r[key]) is not bool:
            raise ValueError(key+' 请传布尔值')
    ornate = style == 'ornate'
    origin = np.asarray(transaction.vec3(r.get('origin', [0., 0., 0.]), '起点'), float)
    w = patch.number(r.get('width', 2.4), '直墙宽', .3, 20.)
    h = patch.number(r.get('height', 2.8 if not ornate else 1.65), '墙高', .3, 12.)
    d = patch.number(r.get('depth', .16 if not ornate else .32), '端面宽', .05, 3.)
    if w < 1.5*d or h < d:
        raise ValueError('墙宽至少为端面宽的 1.5 倍，高度至少为端面宽')
    clear_w = patch.number(r.get('door_width', .75*w), '门洞净宽', .05, w-.04)
    clear_h = patch.number(r.get('door_height', min(.8*h,2.4)), '门洞净高', .05, h-.02)
    cap = .04*h if r.get('cap',False) and not ornate else 0.
    skirt = .06*h if r.get('skirting',False) and not ornate else 0.
    if clear_h <= skirt or clear_h >= h-cap-.001:
        raise ValueError('门洞净高须高于踢脚，且在压顶以下留出门楣')
    asset = r.get('assetId')
    if asset is not None:
        offset, base = _material(asset)
    frame = r.get('frame','tile' if asset is not None else 'plain')
    if frame not in ('tile','plain') or (frame=='tile' and asset is None):
        raise ValueError('frame 选 plain 素面，或指定原生墙板后选 tile 连续饰面')
    from . import wall_face
    sheet=wall_face.template(asset) if frame=='tile' else None
    if frame=='tile' and not sheet and 'frame' in r:
        raise ValueError('该板正反面没有可连续取样的单张原图，请指定 frame=plain 或换实心单图墙板')
    colors = dict(body='#EAD6AD',base='#334958',trim='#407F80',
                  edge='#E2AB54',inset='#F7E4B5',dark='#1D414C') if ornate else dict(
                  body='#D9E1E0',base='#759593',trim='#E3EAE9',
                  edge='#BDCECB',inset='#D4E0DE',dark='#506962')
    palette = r.get('palette', {})
    if not isinstance(palette,dict) or set(palette)-set(colors) or any(
            not isinstance(v,str) or not re.fullmatch('#[0-9a-fA-F]{6}',v) for v in palette.values()):
        raise ValueError('请按 body、base、trim、edge、inset、dark 给出 #RRGGBB 色值')
    colors.update(palette)
    brick = r.get('brick')
    if brick is not None:
        if asset is not None:
            raise ValueError('实体铺砖和原生墙板二选一，不能拿贴图宽度推算砖距')
        if not isinstance(brick,(tuple,list)) or len(brick)!=2:
            raise ValueError('砖格需要宽和高，单位米')
        bx,bz = [patch.number(v,'砖格',.02,10.) for v in brick]
        panel_h = .6*h if ornate else h-cap-skirt
        nx,nz = int(round(w/bx)),int(round(panel_h/bz))
        if not nx or not nz or not math.isclose(nx*bx,w,abs_tol=.00001) or not math.isclose(nz*bz,panel_h,abs_tol=.00001):
            raise ValueError(f'实体砖要铺满净墙面 {w:g} × {panel_h:g} 米，请传整格尺寸')
        if nx*nz>384:
            raise ValueError('每面超过 384 格，请缩短单元或改用原生墙板')
    token = r.get('prefix','kit')
    if not isinstance(token,str) or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,24}',token):
        raise ValueError('prefix 用 1 至 25 位英文字母、数字、下划线或短横线，字母开头')
    if any(k.startswith(token+'_') for k in doc.parts):
        raise ValueError('当前稿已有此前缀，请换 prefix，不能覆盖旧件')
    taken = {p.export_group for p in doc.active_parts()}
    operations, all_ids, joints = [], [], []
    sockets, interfaces = {}, {}
    notes = ['直墙与门洞同宽。每个角的两臂各用同宽墙板，转折时一臂包住另一臂的端面。两次反向转弯后回到整模数。']
    if asset is not None:
        notes.append('整板同向、同高、同倍率，保留原生 UV。横缝沿同一标高延续。端面取原生窄边，转角处有一段墙厚被遮住，竖缝、宽灰缝和背面纹相位可能接不上。')
    if sheet:
        notes.append('门垛、门楣和收边共用原板的纹理比例，按整墙坐标裁取。洞口切到半砖时留断面，侧面折回与背面的相接处可能错纹。')
        notes.append('整板仍是原生件。裁口为本机原图网格，千星不支持模板裁图，转换时需另拼，核对拼装件数和砖缝后再交。')
    else:
        notes.append(('原板没有连续单图，' if frame=='tile' else '')+'门垛、门楣和端头使用素面。')
    if clear_h<1.9:
        notes.append('净高小于 1.9 米，请按实际角色高度判断是否合适。')

    def spin(yaw):
        c,s = round(math.cos(math.radians(yaw))),round(math.sin(math.radians(yaw)))
        return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])

    def seam(a,b,axis,caption):
        joints.append(dict(first=a,second=b,axis=axis,label=caption,inset=.18 if ornate or brick else 0.))

    def unit(key,title,role,pivot,yaw=0,bend=0):
        group = label+'·'+title
        if group in taken:
            raise ValueError(group+' 已有同组实物，请另取套件名')
        start = origin+np.asarray(pivot,float)
        ids = []
        ports = {}
        faces = []
        direction = spin(yaw)
        panel_id = None

        def add(name,at,angle,xyz,size,paint,*,panel=False,tip=0.,solid=True):
            coord,span = np.asarray(xyz,float),np.asarray(size,float)
            rot = spin(angle)
            uid = f'{token}_{key}_{len(ids):03d}'
            ids.append(uid)
            native_plate = panel and asset is not None
            scale = span/base if native_plate else span
            center = coord-offset*scale if native_plate else coord
            row = dict(id=uid,name=title+'·'+name,group=group,position=(at+rot@center).tolist(),
                       size=span.tolist(),rotation=[0.,tip,float(angle)],collision=solid)
            if native_plate:
                if max(scale)>50.:
                    raise ValueError('该墙板沿一轴的倍率会超过 50，请缩小模块或换板')
                row.update(cmd='native',assetId=asset)
                if 'body' in palette:
                    row['appearance']=dict(tint=colors['body'],blend_mode='multiply',color_strength=55)
            else:
                row.update(cmd='create',kind='box',color=colors[paint])
            operations.append(row)
            return row,rot,scale

        def port(host,name,point,normal):
            row,rot,scale = host
            local = (rot.T@(point-np.asarray(row['position'])))/scale
            n = (rot.T@normal)*scale
            row.setdefault('anchors',{})[name] = dict(position=local.tolist(),
                normal=(n/np.linalg.norm(n)).tolist(),up=[0.,0.,1.])
            ports[name] = dict(id=row['id'],position=point.tolist(),normal=normal.tolist())

        def course(at,angle,leg,wrap=0):
            """做一臂。端面保留在模数线上，不在接缝处堆帽子或贴花。"""
            nonlocal panel_id
            count = len(ids)
            def slab(name,low,high,paint,*,panel=False):
                # 实体面砖才退芯。拐角的对接面保留完整厚度，不让饰面留下空槽。
                rim = .04*d if panel and brick else 0.
                front,back = -d/2+rim,d/2-rim
                return add(leg+name,at,angle,[w/2,(front+back)/2,(low+high)/2],
                           [w,back-front,high-low],paint,panel=panel)
            if ornate:
                low,high = .15*h,.75*h
                foot=slab('脚石',0,.084*h,'base')
                slab('下枋',.084*h,.138*h,'trim')
                slab('铜线',.138*h,low,'edge')
            else:
                low,high = skirt,h-cap
                foot=slab('踢脚',0,low,'base') if skirt else None
            plate=slab('饰面',low,high,'body',panel=True)
            if panel_id is None:
                panel_id=plate[0]['id']
            if brick:
                gap = min(bx,bz)*.04
                if wrap:
                    # 接头占去一个墙厚。只截掉被回墙遮住的砖，露出的半砖仍跟随原来的格线。
                    add(leg+'角内承面',at,angle,[w-d/2,wrap*d*.48,(low+high)/2],
                        [d,.04*d,high-low],'body')
                for i in range(nx):
                    for j in range(nz):
                        for sign in (-1,1):
                            left=i*bx+gap/2
                            right=min((i+1)*bx-gap/2,w-d if sign==wrap else w)
                            if right-left<.0001:
                                continue
                            add(leg+'面砖',at,angle,[(left+right)/2,sign*d*.48,low+(j+.5)*bz],
                                [right-left,.04*d,bz-gap],'inset' if (i+j)%2 else 'body',solid=False)
            if ornate:
                slab('横枋',high,.77*h,'edge')
                slab('花带',.77*h,.9*h,'trim')
                repeats=max(1,min(12,round(w/(.36*h))))
                step=w/repeats
                side=min(.071*h,step*.37)
                for i in range(repeats):
                    for sign in (-1,1):
                        x=(i+.5)*step
                        if sign==wrap and x+side*.72>=w-d:
                            continue
                        add(leg+'菱花',at,angle,[x,sign*.515*d,.835*h],
                            [side,.03*d,side],'edge',tip=45.,solid=False)
                        add(leg+'花心',at,angle,[x,sign*.54*d,.835*h],
                            [side*.5,.02*d,side*.5],'inset',tip=45.,solid=False)
                slab('檐线',.9*h,.915*h,'edge')
                slab('压顶',.915*h,.975*h,'dark')
                slab('顶面',.975*h,h,'trim')
            elif cap:
                slab('压顶',high,h,'trim')
            faces.append(ids[count:])
            return foot or plate

        if role in ('wall','corner','inner'):
            first=last=course(start,yaw,'去程' if bend else '',bend)
            end=start+direction@np.array([w,0.,0.])
            outgoing=direction[:,0]
            if bend:
                joint=start+direction@np.array([w-d/2,bend*d/2,0.])
                last=course(joint,yaw+bend*90,'回程')
                outgoing=bend*direction[:,1]
                end=joint+outgoing*w
                axis='XY'[int(np.argmax(np.abs(outgoing)))]
                a,b=faces if outgoing.sum()>0 else reversed(faces)
                seam(a,b,axis,title+'内部')
        else:
            length=w if role=='door' else d
            def piece(name,left,right,bottom,top,paint,*,facing=False):
                host=add(name,start,yaw,[(left+right)/2,0.,(bottom+top)/2],
                         [right-left,d,top-bottom],paint)
                if sheet and facing:
                    # 与直墙的净饰面同一原点，门楣不能从本件的下沿重新起一行砖。
                    z0,net=(.15*h,.6*h) if ornate else (skirt,h-cap-skirt)
                    rect=[left/w,(bottom-z0)/net,right/w,(top-z0)/net]
                    mesh,source=wall_face.cut(sheet,rect,d,w,net,palette.get('body'))
                    row=host[0]
                    row.pop('color')
                    row.pop('kind')
                    row.update(cmd='mesh',scale=row.pop('size'),mesh=mesh)
                    operations.append(dict(cmd='edit',id=row['id'],params=dict(qx_wall_face=source)))
                return host
            if role=='door':
                # 门垛从地面到楣底，真正留出通孔。保留门外的整板纹理，不拉伸门垛。
                pier=(w-clear_w)/2
                bottom=.084*h if ornate else skirt
                top=.975*h if ornate else h-cap
                if clear_h>=top-.001 or clear_h<=bottom:
                    raise ValueError('门高会挤掉门楣或踢脚，请留出收口高度')
                left=right=None
                if bottom:
                    left=piece('左踢脚',0,pier,0,bottom,'base')
                    right=piece('右踢脚',w-pier,w,0,bottom,'base')
                first=piece('左门垛',0,pier,bottom,clear_h,'base' if ornate else 'inset',facing=True)
                last=piece('右门垛',w-pier,w,bottom,clear_h,'base' if ornate else 'inset',facing=True)
                first,last=left or first,right or last
                piece('门楣',0,w,clear_h,top,'trim' if ornate else 'inset',facing=True)
                if top<h:
                    piece('压顶',0,w,top,h,'edge' if ornate else 'trim')
            else:
                bottom=.084*h if ornate else skirt
                top=.975*h if ornate else h-cap
                first=piece('踢脚',0,d,0,bottom,'base') if bottom else None
                core=piece('封口',0,d,bottom,top,'base' if ornate else 'inset',facing=True)
                first=first or core
                if top<h:
                    piece('压顶',0,d,top,h,'edge' if ornate else 'trim')
            end=start+length*direction[:,0]
            outgoing=direction[:,0]
            faces.append(ids[:])
        port(first,'in',start,-direction[:,0])
        if role!='end':
            port(last,'out',end,outgoing)
        if key!='start':
            sockets[role]=first[0]['id']
            interfaces[role]=ports
        all_ids.extend(ids)
        record=dict(name=group,ids=ids,pivot=start.tolist(),role=role)
        return record,faces,end-origin,panel_id

    zero=np.zeros(3)
    start,start_faces,_,_=unit('start','起端','end',zero,180)
    wall,straight,at,tile=unit('wall','直墙','wall',zero)
    outer,turn,at,_=unit('outer','外转角','corner',at,bend=1)
    inner,back,at,_=unit('inner','内转角','inner',at,yaw=90,bend=-1)
    door,opening,at,_=unit('door','门洞','door',at)
    edge,finish,_,_=unit('end','收边','end',at)
    # 只量直接相接的臂。整只 L 的包围盒包含故意留空的内院，不能把它报成缺口。
    for a,b,axis,name in [(start_faces,straight,'X','起端 → 直墙'),(straight,turn,'X','直墙 → 外转角'),
                          (turn,back,'Y','外转角 → 内转角'),(back,opening,'X','内转角 → 门洞'),
                          (opening,finish,'X','门洞 → 收边')]:
        seam(a[-1],b[0],axis,name)
    items=[wall,outer,inner,door,edge]
    # mesh 的原有入口只接几何和姿态，接口随同批次的 edit 写入。
    for i,row in enumerate(operations):
        if row['cmd']=='mesh' and 'anchors' in row:
            operations[i+1]['anchors']=row.pop('anchors')
    return dict(operations=operations,items=items,groups=[x['name'] for x in items],
                overview=all_ids,joints=joints,panel=tile,sockets=sockets,interfaces=interfaces,
                dimensions=[w,d,h],style=style,frame='tile' if sheet else 'plain',opening=dict(width=clear_w,height=clear_h),
                notes=notes,message='五种原型和一个反向起端。整套登记用 items，出图加 overview，分件导出只用 groups。')


def register(doc, obs, r, actor):
    name = _name(r)
    work = deepcopy(doc)
    items = r.get('items')
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise ValueError('请给出 1 至 128 个独立构件')
    results = {}
    for row in items:
        if not isinstance(row, dict) or not row.get('ids'):
            raise ValueError('每个构件须明确名称和原件编号')
        info = dict(name=row.get('name'), ids=row['ids'], classification=dict(kit=name, role=row.get('role','')),
                    description=row.get('description', ''))
        if 'pivot' in row:
            info['pivot'] = row['pivot']
        key, recipe = assembly.capture(work, obs, info)
        patch.update_project(work, dict(upsertDefinitions={key:recipe}))
        results[key] = assembly.describe(recipe)
    # 复用配方提交过程，避免前几件写入、最后一件失败的半套状态。
    result = proposals.commit_plan(doc, work, obs, r, actor, '登记成套构件 · '+name)
    return dict(result, kit=name, definitions=results)


def export(doc, obs, r):
    from ..protocol.blender_groups.direct_export import export_prefabs
    from ..io.exchange import verify
    groups = r.get('groups')
    if (not isinstance(groups, list) or not 1<=len(groups)<=128 or
            not all(isinstance(k,str) and k.strip() for k in groups) or len(set(groups))!=len(groups)):
        raise ValueError('请列出本次要导出的不同构件组名')
    present = {p.export_group for p in doc.exportable_parts() if p.kind not in ('group','light','environment')}
    missing = set(groups)-present
    if missing:
        raise ValueError('没有可交付实体的组：'+'、'.join(sorted(missing)))
    if any(p.kind in ('light','environment') and p.export_group in groups for p in doc.exportable_parts()):
        raise ValueError('请把灯光与天色分开，使用普通的分组导出')
    opts = {k:r[k] for k in ('directory','quality','host_scale','accept_loss','loss_token','part_quality') if k in r}
    opts.update(cmd='export_prefabs',groups=groups,preview_only=r.get('preview_only',True))
    if type(opts['preview_only'])!=bool:
        raise ValueError('请明确是否仅预览导出')
    result = export_prefabs(doc,obs,opts)
    if not result['written']:
        return result
    checks = []
    for path in result['files']:
        record = verify(doc,obs,dict(cmd='verify',path=path))
        checks.append(dict(path=path,checked=record['checked'],parts=len(record.get('origins',{})),
                           discrepancies=len(record.get('file_discrepancies',[])),reason=record.get('reason','')))
    return dict(files=result['files'],written=True,readback=checks,receipts=result['receipts'],
                count=len(checks),checked=len(checks)==len(groups) and all(v['checked'] for v in checks),
                game=result['game'],message='已按实际文件逐份读回，核对数量和分组；没有游戏实测')
