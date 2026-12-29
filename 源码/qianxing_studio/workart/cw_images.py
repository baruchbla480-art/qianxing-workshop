"""Pillow 隔离进程。只接收 cw_evidence 检查后的工坊图片和自动生成目录。"""
import hashlib
import json
from pathlib import Path
import sys


def album_layout(count):
    # 五件墙组同排，便于对照两种不同的转角。其他图册沿用原尺寸。
    columns,w,h,cover_h = (5,424,386,880) if count==5 else (3,484,354,595)
    return columns,w,h,columns*w+(columns-1)*24,cover_h


def album(out, spec):
    """把本次拍摄的原图按顺序排在同一页，保留每一件的完整视野。"""
    import os
    from PIL import Image, ImageDraw, ImageFont
    fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    def font(size,heavy=False):
        for file in (('msyhbd.ttc' if heavy else 'msyh.ttc'),'simhei.ttf','simsun.ttc'):
            if (fonts/file).is_file():return ImageFont.truetype(str(fonts/file),size)
        return ImageFont.load_default(size=size)
    deep='#193839'
    ink='#244243'
    ochre='#EBBD78'
    cards=spec['photos']
    cols,w,h,hero,cover_h=album_layout(len(cards))
    rows=(len(cards)+cols-1)//cols
    top=122+(cover_h+30 if spec['cover'] else 0)
    page=Image.new('RGB',(hero+60,top+rows*(h+84)+24),'#EBEAE4')
    draw=ImageDraw.Draw(page)
    draw.rectangle((0,0,page.width-1,93),fill=deep)
    draw.rectangle((30,26,36,67),fill=ochre)
    draw.text((58,46),spec['title'],anchor='lm',fill='white',font=font(34,True))
    draw.text((page.width-31,46),f"构件图册   /   {len(cards):02d}",anchor='rm',fill=ochre,font=font(24))
    if spec['cover']:
        with Image.open(spec['cover']['image']) as im:page.paste(im,(30,122))
    for i,card in enumerate(cards):
        x=30+(i%cols)*(w+24)
        y=top+(i//cols)*(h+84)
        with Image.open(card['image']) as im:page.paste(im,(x,y))
        draw.rectangle((x,y+h,x+w-1,y+h+62),fill='white')
        draw.text((x+18,y+h+30),f'{i+1:02d}',font=font(21,True),fill='#A46432',anchor='lm')
        label=card['name'].removeprefix(spec['title']+'·')
        f=font(23,True)
        if draw.textlength(label,font=f)>w-172:
            while len(label)>1 and draw.textlength(label+'…',font=f)>w-172:label=label[:-1]
            label+='…'
        draw.text((x+66,y+h+30),label,font=f,fill=ink,anchor='lm')
        draw.text((x+w-19,y+h+30),str(card['count'])+' 件',font=font(18),fill='#536B6A',anchor='rm')
    page.save(out/'图册.png')
    return dict(size=list(page.size))


def main():
    sys.path.append(str(Path(sys.prefix)/'Lib/site-packages'))
    data=json.load(sys.stdin)
    out=Path(data['out'])
    if 'album' in data:return album(out,data['album'])
    sys.path.insert(0,str(Path(__file__).resolve().parent/'library/疯狂世界/scripts'))
    from check_landmark import check
    from compare_vistas import compare
    from review_views import review
    if 'cutout' in data:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from cw_cutout import make
        return make(data['cutout'],out)
    if 'files' in data:
        paths=[Path(s) for s in data['files']]
        result=review(paths,out,record=data.get('record'),note=data.get('note'))
        result['hashes']=[dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for path in paths]
        return result
    spec=data['spec']
    for stage in data['stages']:
        for i,(name,view) in enumerate(spec['views'].items()):
            shot=view[stage]
            cam=shot['camera']
            folder=out/stage/str(i)
            folder.mkdir(parents=True,exist_ok=False)
            manifest=dict(version=1,settings=dict(resolution=[cam['width'],cam['height']]),views=[
                dict(kind='vista',name=name,file=shot['path'],sha256=shot['sha256'],location=cam['location'],
                     target=cam['rotation'],lens=cam['lens'],cutaway=False,hide_backdrop=False,scale_mannequin=False)])
            (folder/'render_manifest.json').write_text(json.dumps(manifest),encoding='utf8')
        # 原程序使用一份清单和统一分辨率。不同视角可独立取景，但统一画幅。
        entries=[]
        for i in range(len(spec['views'])):
            item=json.loads((out/stage/str(i)/'render_manifest.json').read_bytes())
            if item['settings']!=manifest['settings']:raise ValueError('同一组地标图片须使用统一画幅')
            entries+=item['views']
        manifest['views']=entries
        (out/stage/'render_manifest.json').write_text(json.dumps(manifest),encoding='utf8')
    path=out/'landmark.json'
    path.write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf8')
    result=check(path,data['stages'][-1])
    result['evidence']=str(path)
    if len(data['stages'])==2:
        result['comparisons']=[compare(out/'blockout',out/'final',name,out/f'comparison_{i}.png',
                                    crop=spec.get('crop'),lighting_study=spec.get('lighting_study',False))
                               for i,name in enumerate(spec['views'])]
    return result


if __name__=='__main__':
    print(json.dumps(main(),allow_nan=False))
