"""渡口工作副本及本机侧栏。浏览器仅能提交白名单状态，不接受文件名或脚本。"""
from pathlib import Path
import json,sys,os,secrets,base64,threading,subprocess,webbrowser
from http.server import BaseHTTPRequestHandler,HTTPServer
from uuid import uuid4
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from harbor.model import *
from harbor.web import page
from harbor.runner import job
from harbor.pack import package,verify

def identity():
    return dict(project_id='tide-pier',instance_id=uuid4().hex,lineage_id=uuid4().hex,revision=1)
def check_state(st):
    if st.get('style') not in ('wood','stone'):raise ValueError('未启用的结构')
    for key in ('paint','placed','locks'):
        if type(st[key])!=dict or len(st[key])>1200:raise ValueError('选择超限')
    if len(st['placed'])>72 or any(type(st[k])!=bool for k in ['compact','block','accent']):raise ValueError('状态无效')
    if not isinstance(st['keep'],list) or not all(isinstance(x,str) for x in st['keep']):raise ValueError('保留范围无效')
    for i,v in st['placed'].items():
        if set(v)!={'code','scale','angle','host','local'} or v['code'] not in IDS:raise ValueError('未知素材')
        if not i.startswith('placed.'):
            if i in ('cargo','case'):
                if v['code']!=recipe(st['style'],st['n'])[i]['a'] or not v['host'].startswith('plank.'):raise ValueError('行李仅可在甲板重排')
            elif not i.startswith('pendant.') or v['code'] not in LAMPS:raise ValueError('不可覆盖既有整件')
    return build(st)
def valid_view(v,rows):
    if not isinstance(v,dict) or any(i not in rows for i in v['sel']):raise ValueError('未知选件')
    hit=v.get('picked')
    if hit:
        r=rows[hit['id']]
        vertices,faces=geometry(r,{str(r['a']):asset(r['a'])} if r.get('a') else {})
        points=tx(np.array(vertices)[np.array(faces)[hit['triangle']]],world(r))
        a,b,c=points
        normal=np.cross(b-a,c-a);normal/=np.linalg.norm(normal)
        uv=np.linalg.lstsq(np.stack((b-a,c-a)).T,np.array(hit['where'])-a,rcond=None)[0]
        if not (min(uv)>-.001 and sum(uv)<1.001 and abs(np.dot(normal,np.array(hit['where'])-a))<.0002 and np.dot(normal,hit['normal'])>.999):
            raise ValueError('命中与当前三角面不符，重新点选')
    im=base64.b64decode(v['image'].split(',')[1],validate=True)
    if not im.startswith(b'\xff\xd8\xff'):raise ValueError('缺少实际截图')
    from PIL import Image
    import io
    with Image.open(io.BytesIO(im)) as pic:
        if pic.format!='JPEG' or pic.width*pic.height>5000000:raise ValueError('截图规格不符')
        pic.verify()
    return im
def publish(st,ident,dest):
    a=job('create',dest=dest,state=st,ident=ident)
    b=job('export',src=dest)
    if a!=b:raise ValueError('新工程重开不一致')
    return b

class Session:
    def __init__(self,src=None):
        self.key=secrets.token_urlsafe(22);self.ident=identity();self.id=self.ident['instance_id']
        self.directory=safe(WORK/'续改'/self.id[:10],new=True)
        self.directory.mkdir(parents=True)
        self.path=self.directory/'初稿.blend'
        if src:
            safe(src,file=True)
            samples=(WORK/'木构挑檐.blend',WORK/'石拱铜顶.blend',WORK/'斜挂/木撑/试挂.blend',WORK/'斜挂/石拱/试挂.blend')
            if WORK/'续改' not in src.parents and src not in samples:raise ValueError('请选择渡口副本')
            job('fork',src,self.path,ident=self.ident)
            current=job('read',self.path)
        else:current=publish(initial(),self.ident,self.path)
        self.current=current;self.last=None;self.note=None;self.seal()
    def seal(self):
        self.sha=digest(self.path.read_bytes());self.rev=self.current['ident']['revision']
        write(self.directory/('第%d版.json'%self.rev),dict(sha=self.sha,path=self.path.name,ident=self.current['ident'],
              state=self.current['state'],history=self.current['history'],previousN=self.current.get('previousN'),
              manual=self.current['manual'],game=False))
    def html(self):
        if self.current['manual']:raise ValueError('此稿有 Blender 手改，请用继续编辑保留真实网格')
        return page(self.current['state'],dict(id=self.id,rev=self.rev,key=self.key,view=self.current['view'],
                                              previousN=self.current.get('previousN')))
    def check(self,rev):
        if not (rev==self.rev and digest(safe(self.path,file=True).read_bytes())==self.sha):raise ValueError('版本或文件已变化，保留现场')
    def handle(self,request):
        action,rev,st,v=(request[k] for k in ('action','rev','state','view'))
        self.check(rev)
        if action not in ('send','save','out','actual','plan','arrange','receive'):raise ValueError('未知动作')
        if v['state']!=st or v['version']!=rev:raise ValueError('画面代次过期')
        rows=check_state(st);guard(build(self.current['state']),rows)
        image=valid_view(v,rows)
        clean={k:x for k,x in v.items() if k not in ('image','state')}
        budget=request.get('budget',999)
        if type(budget)!=int or not 1<=budget<=9999:raise ValueError('预算须为 1 到 9999 的整数')
        if action=='receive':
            if not self.note or not (self.note/'本地提案.json').is_file():raise ValueError('此批注还未收到提案')
            entry=json.loads(safe(self.note/'本地提案.json',file=True).read_bytes())
            if (entry['ident']!=self.current['ident'] or entry['sha']!=self.sha or
                entry['note']!=digest(safe(self.note/'选件.json',file=True).read_bytes()) or
                entry['base']!=digest(serialize(st))):raise ValueError('提案与工作稿或当前预演不对应')
            proposal=entry['proposal'];target=entry['target']
            test=copy.deepcopy(st)
            if target in test['placed'] or not target.startswith('placed.'):raise ValueError('拒绝越界替换')
            test['placed'][target]=proposal['placed'][target]
            if test!=proposal:raise ValueError('提案超出单灯范围')
            guard(rows,check_state(proposal))
            return dict(proposal=proposal,message=entry['message'],target=target)
        if action=='arrange':
            from harbor.layout import arrange
            proposed,plan=arrange(st)
            return dict(message='窗前行李区已预排 · 保留座椅、岸灯与跨界件',proposal=proposed)
        if action=='plan':
            from harbor.layout import route_test,contacts,clock_survey,clear_sign
            from harbor.pack import merge
            needed=len(merge(rows,st['keep'])[0]) if st['compact'] else len(rows)
            route=route_test(st)
            bearings=contacts(st)
            support=[i for i,a in bearings.items() if a.get('misses')]
            feet=bearings['seat']['patches']
            gaps=[abs(q['gap_mm']) for q in feet if q['gap_mm'] is not None]
            chair=f"椅脚 {sum(q['ok'] for q in feet)}/{len(feet)}"
            if gaps:chair+=f'，最大偏差 {max(gaps):.1f} 毫米'
            views=clock_survey(st)
            amount='、'.join(str(n) for n in views['visible'])
            detail=f"钟面可见点 {amount}（各 {views['views'][0]['samples']}）"
            if views['blockers']:detail+=' · 遮挡最多 '+rows[views['blockers'][0]]['l']
            fix=clear_sign(st,views)
            before=build(self.current['state'])
            changes=sum(1 for i in set(rows)|set(before) if rows.get(i)!=before.get(i))
            narrow='路径最窄 %.2f 米'%route['minimum_width'] if route['ok'] else '通路问题 '+str(route['issues'][0]['first'])
            text=f'预计 {needed} 件 / 上限 {budget} · 变动 {changes} 个源件 · '+narrow
            text+=(' · 缺承托 '+','.join(support[:4]) if support else '')+(' · 超预算' if needed>budget else '')
            return dict(message=text+' · '+chair+' · '+detail+' · 本地量尺',survey=views,
                        feet=feet,support=support,fix=fix)
        if action in ('send','save'):
            uid=uuid4().hex[:10];folder=self.directory/('批注-'+uid)
            write(folder/'视口.jpg',image);write(folder/'选件.json',dict(**clean,ident=self.current['ident'],sha=self.sha,state=st,frame=digest(image)))
            if action=='send':self.note=folder;return dict(message='已交到本地主对话收件目录 · '+self.id[:10]+' / '+uid+'，未自动发消息')
            pending=self.directory/('待验-'+uid+'.blend')
            job('apply',self.path,pending,state=st,view=clean)
            result=job('read',pending)
            self.check(rev)
            if (result['ident']!={**self.current['ident'],'revision':rev+1} or result['manual'] or result['state']!=st or result['view']!=clean):raise ValueError('工程回读不一致，沿用上一版')
            dest=safe(self.directory/f'渡口-{rev+1}.blend',new=True)
            pending.rename(dest);self.path=dest;self.current=result;self.seal()
            return dict(message='已重开核对 · '+str(dest),file=dest.name,rev=self.rev,previousN=result.get('previousN'))
        if st!=self.current['state']:raise ValueError('请先确认保存副本，试改不会进入实账')
        if action=='out':
            new=self.directory/('导出-'+uuid4().hex[:7])
            # 仅用相同文件的已重开快照。手工文件走独立导出入口重新求值。
            if self.current['manual']:raise ValueError('手改稿需要 Blender 重新求值')
            result=self.current
            self.check(rev)
            package(result['rows'],st,result['ident'],new,budget)
            self.check(rev)
            self.last=new
        if not self.last:raise ValueError('尚未导出当前副本')
        dest=self.last
        data=verify(dest/'输入/request.json',dest/'千星候选')
        if data['revision']!=rev:raise ValueError('上次导出为旧版')
        rb=json.loads((dest/'千星候选/readback.json').read_bytes())
        source=json.loads((dest/'输入/source.json').read_bytes())
        pick=v['sel'][:1]
        links=source['origins']
        recs=[r for r in rb['records'] if not pick or pick[0] in links[r['part_id']]]
        ids=sorted({i for r in recs for i in links[r['part_id']]})
        return dict(message=f"回读 {data['pieces']} 件 · 命中 {len(recs)} 件 · {dest.name} · 游戏未验",ids=ids if pick else [])
def server(sess,port=0):
    endpoint='/'+secrets.token_urlsafe(18)
    class Handler(BaseHTTPRequestHandler):
        timeout=10
        def handle(self):
            try:super().handle()
            except (ConnectionResetError,BrokenPipeError):return
        def log_message(self,*args):pass
        def reply(self,status,data,typ='application/json'):
            self.send_response(status);self.send_header('Content-Type',typ+'; charset=utf-8')
            self.send_header('Referrer-Policy','no-referrer');self.send_header('Cache-Control','no-store')
            self.send_header('X-Frame-Options','DENY');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def valid(self):
            return self.headers.get('Host')==addr and self.path==endpoint
        def do_GET(self):
            if self.headers.get('Host')==addr and self.path==endpoint+'/compare':
                return self.reply(200,safe(OUT/'拼法对照.html',file=True).read_bytes(),'text/html')
            if not self.valid():return self.send_error(404)
            try:self.reply(200,sess.html(),'text/html')
            except Exception as e:self.reply(409,str(e).encode(),'text/plain')
        def do_POST(self):
            if not self.valid() or self.headers.get('Origin')!='http://'+addr or self.headers.get('X-Harbor')!=sess.key or self.headers.get_content_type()!='application/json':
                return self.send_error(403)
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<=5000000:raise ValueError('数据过大')
                self.reply(200,serialize(sess.handle(json.loads(self.rfile.read(n)))))
            except Exception as e:self.reply(409,serialize(dict(error=str(e)[-280:])))
    h=HTTPServer(('127.0.0.1',port),Handler);addr='127.0.0.1:'+str(h.server_port)
    return h,'http://'+addr+endpoint

if __name__=='__main__':
    op=sys.argv[1]
    src=Path(sys.argv[2]).absolute() if len(sys.argv)>2 else WORK/'木构挑檐.blend'
    if op=='continue':
        if WORK/'续改' not in src.parents:raise ValueError('请把已保存的续改副本拖到此入口')
        job('open',src)
    elif op=='package':
        if WORK/'续改' not in src.parents:raise ValueError('请选择续改副本')
        result=job('export',src)
        dst=safe(src.parent/('导出-'+uuid4().hex[:8]),new=True)
        print(package(result['rows'],result['state'],result['ident'],dst)['counts'],dst)
    else:
        s=Session(src)
        if op=='try':job('open',s.path)
        elif op=='web':
            h,url=server(s);print('本地工作副本',s.path,'关闭此窗口可停止联动。',flush=True)
            if not os.environ.get('HARBOR_BACKGROUND'):webbrowser.open(url)
            write(s.directory/'本机会话.txt',url.encode());h.serve_forever()

