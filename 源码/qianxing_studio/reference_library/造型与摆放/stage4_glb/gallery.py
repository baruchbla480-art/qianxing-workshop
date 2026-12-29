"""相机、比例与照明固定。2D 投影只用于直观看同机位差别，数值检查另读真实模型。"""
from __future__ import annotations

from base64 import b64encode
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import numpy as np

from .inspect_gia import camera,project
from stage4.safe import write_new,serialize
from .pipeline import TITLES,CASES,local_path

SHOTS = (
    ('正面',0,0,(0,.394,0),.55,.88,500,800),
    ('斜上',37,19,(0,.394,0),.55,.88,500,800),
    ('侧面',90,0,(0,.394,0),.55,.88,500,800),
    ('背面',162,-10,(0,.394,0),.55,.88,500,800),
    ('徽记',0,0,(0,.315,0),.144,.144,640,640),
    ('局改细节',0,0,(.03171875,.34671875,0),.035,.035,640,640),
    ('底座',29,23,(0,.040,0),.404,.248,808,496),
)


def photo(scene,shot):
    _,yaw,pitch,center,w,h,nx,ny = shot
    frame,z = project(scene,center,camera(yaw,pitch),(w,h),(nx,ny),shade=shot[0] not in ('徽记','局改细节'))
    frame[~np.isfinite(z)] = [243,241,231]
    return Image.fromarray(frame)


def png(img):
    b = BytesIO()
    img.save(b,format='PNG',compress_level=6)
    return b.getvalue()


def font(px):
    return ImageFont.truetype('msyh.ttc',px)


def contact(images,titles,captions,heading,footer):
    w,h = images[0].size
    cols = len(images)
    width = 64+w*cols+16*(cols-1)
    canvas = Image.new('RGB',(width,h+202),'#f9f8f2')
    draw = ImageDraw.Draw(canvas)
    draw.text((32,21),heading,fill='#163d36',font=font(30))
    draw.text((width-33,29),'同机位正交投影   /   仅本地回读',fill='#5f746c',font=font(19),anchor='ra')
    for i,(img,title,note) in enumerate(zip(images,titles,captions)):
        x=32+i*(w+16)
        draw.text((x,84),title,fill='#1b3b36',font=font(24))
        draw.text((x,120),note,fill='#6a6054',font=font(18))
        canvas.paste(img,(x,154))
    draw.text((32,h+163),footer,fill='#5f746c',font=font(17))
    return canvas


def gallery(dest,scenes,proofs):
    local_path(dest)
    labels = ['整灯原稿','旧体素回读','局改 GLB']+list(TITLES)+['忽略保护的反例']
    names = ['原稿','体素','局改'] + [case[0] for case in CASES] + ['反例']
    counts = [None,proofs['体素']['decorations'],None]+[proofs[k]['decorations'] for k in names[3:]]
    notes = [
        '原有 442 面。两片三角面共用一张双色徽记。',
        '旧整灯体素包，仅重新解码比较。提手内孔与徽记损失明显。',
        '新副本。只改徽记 11 × 11 像素区域，原片的几何和 UV 保留。',
        '将十六边底座转为白模圆柱，徽记由四个不同高度的矩形组成。',
        '恢复原底座的十六边轮廓，保留徽记斜边。',
        '再恢复 64 × 64 原像素边缘。正面加密采样无失色。',
        '局改后逐像素输出。近色朱边、青色单点和深色细线保留。',
        '只将菱形台阶转为直边，小印和底座不动。',
        '同一局改副本，底座转圆，保留小印。斜边的像素内部有色差。',
        '主动跳过局改保护并合并近色。对比用，未列入可选方案。']
    items=[]
    keep={}
    for i,(key,label) in enumerate(zip(names,labels)):
        images=[]
        for j,shot in enumerate(SHOTS):
            photo_i = photo(scenes[key],shot)
            if (j==0 and i in [0,1,3,5]) or (j==5 and i in [2,6,9]):
                keep[i,j]=photo_i
            images.append('data:image/png;base64,'+b64encode(png(photo_i)).decode())
        items.append({'title':label + (f' · {counts[i]} 件' if counts[i] else ''),
                      'note':notes[i],'images':images, 'control':2 if i in (2,6,7,8,9) else 0})
    summary=contact([keep[k,0] for k in [0,1,3,5]],[items[k]['title'] for k in [0,1,3,5]],
                    ['442 面 · 64 × 64 PNG','原有文件重新解码 · 预算 272 件',
                     '底座转圆 · 菱形台阶改直边','十六边底座 · 徽记按像素铺色'],
                    '同一盏灯的四种轮廓',
                    '全部按同一坐标与同一比例显示。只模拟几何和底色，光泽、材质与实机显示尚未校准。')
    mark=contact([keep[k,5] for k in [2,6,9]],[items[k]['title'] for k in [2,6,9]],
                 ['原贴图局部补印 · 11 × 11 像素选区','小印保留 121 / 121 个色心',
                  '小印仅保留 51 / 121 个色心'],
                 '穿过 UV 对角接缝的小印',
                 '局改区域放大。同一正面相机，屏幕右侧对应原贴图左上角。反例的深色细线和近色朱边丢失。')
    write_new(dest/'整灯同机位.png',png(summary))
    write_new(dest/'印记同机位.png',png(mark))
    payload = serialize({'items':items,'shots':[q[0] for q in SHOTS]}).decode()
    write_new(dest/'提灯对照.html',PAGE.replace('__DATA__',payload).encode())


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>提灯 · 原稿与回读</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f9f8f2;color:#163d36;font:16px/1.6 "Microsoft Yahei",sans-serif}
main{margin:auto;max-width:1180px;padding:24px 3.5%}h1{font:600 30px/1.3 serif;margin:0}small{color:#6c766b}
header,nav,.legend{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{margin-bottom:20px}nav{justify-content:flex-start;gap:6px}button,select{font:inherit;border-radius:7px;border:1px solid #cfcbbc;color:inherit;background:transparent;padding:5px 13px;cursor:pointer}
button[aria-pressed=true]{background:#214b43;color:white;border-color:#214b43}
.grid{display:grid;grid-template-columns:minmax(235px,1fr) minmax(0,2fr);gap:24px}label{display:block;font-size:14px;font-weight:bold;margin-bottom:4px}
select{width:100%;background:#fffdf8}.tip{font-size:14px;margin:17px 0 24px}input{accent-color:#b57137;width:100%;margin:14px 0}p{margin-top:5px}
#frame{position:relative;height:clamp(390px,74vh,830px);background:#f3f1e7;overflow:hidden;border-radius:12px}
#frame img{position:absolute;width:100%;height:100%;object-fit:contain}#original{clip-path:inset(0 calc(100% - var(--cut)) 0 0)}
#frame i{position:absolute;top:0;bottom:0;left:var(--cut);border-left:1px solid #b57137}
.legend{font-size:14px;margin-bottom:8px}hr{border:0;border-top:1px solid #ddd5c5;margin:18px 0}
@media(max-width:770px){.grid{grid-template-columns:1fr;gap:5px}main{padding:16px}.tip{margin:8px 0}#frame{height:53vh}h1{font-size:24px}.fine{display:none}}
</style>
<main><header><h1>提灯 · 轮廓与印记</h1><small>本地几何回读　/　预算 272 件　/　未进游戏</small></header>
<div class="grid"><aside>
<label for="pick">选择一个对照版本</label><select id="pick"></select>
<p id="tip" class="tip"></p><nav id="angles" aria-label="相机"></nav>
<hr><label for="wipe">拖动分隔线，对齐原稿与回读</label>
<input type="range" id="wipe" min="0" max="100" value="48">
<nav><button id="left">只看原稿</button><button id="half">一半一半</button><button id="right">只看回读</button></nav>
<p class="fine"><small>整灯按统一正交机位显示。徽记、局改细节用未加光照的真实底色。三棱柱使用本地实物网格，盒和圆柱使用项目白模标尺。材质反光、实机染色与极薄面效果待试。</small></p></aside>
<section><div class="legend"><b id="lhs"></b><span id="rhs"></span></div>
<div id="frame"><img id="actual" alt="所选版本"><img id="original" alt="对应原稿"><i></i></div></section></div></main>
<script>
const data=__DATA__, el=id=>document.getElementById(id), pick=el('pick'),wipe=el('wipe');
let shot=0;
function draw(){
 const item=data.items[+pick.value], source=data.items[item.control];
 el('actual').src=item.images[shot];el('original').src=source.images[shot];
 el('lhs').textContent=source.title;el('rhs').textContent=item.title;el('tip').textContent=item.note;
 Array.from(el('angles').children).forEach((b,i)=>b.setAttribute('aria-pressed',String(i===shot)));
 el('frame').style.setProperty('--cut',wipe.value+'%');
}
data.items.forEach((x,i)=>{if(i===0||i===2)return;pick.add(new Option(x.title,i))});
data.shots.forEach((s,i)=>{const b=document.createElement('button');b.textContent=s;b.onclick=()=>{shot=i;draw()};el('angles').append(b)});
pick.value='3';pick.onchange=draw;wipe.oninput=()=>el('frame').style.setProperty('--cut',wipe.value+'%');
for(const [name,n] of [['left',100],['half',50],['right',0]])el(name).onclick=()=>{wipe.value=n;draw()};
draw();
</script></html>"""
