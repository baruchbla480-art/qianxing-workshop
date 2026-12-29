"""工坊内的副本拆件。直接复用拆件原始 JS，数据走管道，不交给它任何用户路径。"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess

from ..config import checked_path,EXPORT,WORK
from ..bridge.split_contract import SPLIT
from ..modeling.scene_layout import _check
from ..protocol import wire
from ..protocol.files import available,atomic_write,filename

_RULES={
    'list':('列件','','root offset'),
    'split':('拆成新根','root ids','name'),
    'move':('移动装饰','root ids target',''),
    'order':('改序','root ids index',''),
    'ungroup':('解除实体组','root','ids'),
    'rename':('改名','root name','ids'),
    'select':('选根另存','ids',''),
    'extract':('拆成独立件','','ids root remove_parent collision'),
    'to_gia':('转为 GIA','ids','name'),
    'attachments':('生成挂点','root','target'),
    'attachment_add':('自填挂点','root name display_name','target pos_x pos_y rot_x rot_y'),
}

def _options(opts,mode):
    label,mandatory,allowed=_RULES[mode]
    fields=opts.keys()-{'mode','sha256'}
    if mode=='attachment_add' and 'specs' in fields:
        mandatory,allowed='root specs','target'
    if not set(mandatory.split())<=fields<=set((mandatory+' '+allowed).split()):
        raise ValueError(label+'参数不符。必填 '+mandatory+'，可选 '+allowed)
    opts=dict(opts)
    for key in fields & {'root','target'}:
        value=opts[key]
        if mode!='attachment_add':
            if type(value)!=int or value>4294967295:
                raise ValueError(key+' 需要 32 位非负整数')
        else:
            if isinstance(value,str) and (not 1<=len(value)<=20 or not value.isascii() or not value.isdecimal()):
                raise ValueError(key+' 需要非负十进制编号')
            value=int(value)
            if value>2**64-1:
                raise ValueError(key+' 超出 64 位编号范围')
            opts[key]=str(value) if value>2**53-1 else value
    if mode!='attachment_add' and 'name' in opts and (not opts['name'].strip() or len(opts['name'])>120):
        raise ValueError('名称不能全空白或超过 120 字')
    return label,opts

def _envelope(data,gil):
    if len(data)<24:
        raise ValueError('文件过短')
    total,marker,version,kind,size=struct.unpack_from('>5I',data)
    if total!=len(data)-4 or marker!=1 or kind!=(2 if gil else 3) or size>len(data)-20:
        raise ValueError('文件类型、头部或长度不符')
    if version!=806 or size!=len(data)-24 or data[-4:]!=b'\0\0\x06\x79':
        raise ValueError('文件头标或尾部不符')
    payload=data[20:20+size]
    fields=wire.parse_fields(payload)
    if not fields:
        raise ValueError('文件没有可读取的内容')
    if wire.rebuild_message(fields)!=payload:
        raise ValueError('未知字段无法无损回读，未另存')

def _process(data,gil,opts):
    node=os.getenv('QIANXING_NODE') or shutil.which('node')
    if not node:
        raise ValueError('拆件需要本机 Node，请检查 QIANXING_NODE')
    base=Path(__file__).resolve().parent/'splitter'
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','PATH')}
    packet=json.dumps(dict(gil=gil,options=opts),ensure_ascii=False).encode()+b'\n'+data
    try:
        p=subprocess.run([node,'--permission','--allow-fs-read='+str(base),'--max-old-space-size=768',str(base/'run.mjs')],
                 cwd=base,input=packet,env=env,capture_output=True,timeout=100,
                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError('拆件进程未启动或超时，未另存') from exc
    if p.returncode:
        raise ValueError('拆件未另存。'+p.stderr.decode('utf8','replace')[:650])
    line,sep,out=p.stdout.partition(b'\n')
    if not sep or len(line)>4*1024**2:
        raise ValueError('拆件结果异常或列表过大，未另存')
    return json.loads(line),out

def execute(r):
    _check({k:v for k,v in r.items() if k in SPLIT},dict(type='object',properties=SPLIT,required=['path']),'拆件')
    path=checked_path(r['path'],{'.gia','.gil'})
    opts=r.get('options',{})
    mode=opts.get('mode','list')
    gil=path.suffix.lower()=='.gil'
    if (gil and mode in ('split','select')) or (not gil and mode in ('extract','to_gia')):
        raise ValueError('这项操作与副本格式不匹配')
    level_copy=gil and mode in ('attachments','attachment_add')
    if level_copy and not path.is_relative_to(WORK):
        raise ValueError('挂点转换只读工作区里的独立 GIL 副本')
    label,opts=_options(opts,mode)
    if mode=='rename' and gil and not opts.get('ids'):
        raise ValueError('GIL 改名需要装饰编号')
    if path.stat().st_size>128*1024**2:
        raise ValueError('本地拆件进程一次最多读取 128 MiB')
    data=path.read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if 'sha256' in opts and digest!=opts['sha256']:
        raise ValueError('源文件已变化，请重新预演')
    _envelope(data,gil)
    # 原程序生成 GIA 标签时默认取当前秒。用源副本的时间使预演与另存字节一致。
    report,out=_process(data,gil,dict(opts,timestamp=int(path.stat().st_mtime)))
    details=report.pop('summary',{})
    report.update(source_sha256=digest,source=str(path),mode=mode,details=details,written=False,
                  preview=bool(r.get('preview_only',True)),format=path.suffix[1:].lower())
    report.setdefault('roots',[])
    report.setdefault('rows',[])
    report['summary']=f"{label} · 根 {report.get('root_count',len(report['roots']))}，列表 {report.get('row_count',len(report['rows']))} 项"
    if mode=='list':return report
    suffix='.gia' if mode=='to_gia' else path.suffix.lower()
    _envelope(out,suffix=='.gil')
    if mode=='extract':
        report['summary']=f"提取 {details['removedDecorations']} 件，移除 {details['removedParents']} 个空根"
    elif mode=='to_gia':
        report['summary']=f"转 GIA · {report['root_count']} 根，{details['decorations']} 装饰，{details['members']} 成员，{details['graphs']} 图"
    elif mode=='attachments':
        report['summary']=f"生成左手和头挂点 · 预制件和 {details['count']} 个实例"
    elif mode=='attachment_add':
        hosts='预制件和 ' if details['prefabUpdated'] else ''
        report['summary']=f"新增或更新 {len(set(details['names']))} 个挂点 · {hosts}{details['count']} 个实例"
    elif mode=='split':
        report['summary']=f"拆出 {details['count']} 件 · 新根 {details['created']}"
    elif mode=='ungroup':
        report['summary']=f"解除 {details['count']} 个成员 · "+('已拆空并移除组' if details['removedGroup'] else '组保留')
    if details.get('warnings'):
        report['summary']+=f" · {len(details['warnings'])} 条提示"
    report.update(format=suffix[1:],sha256=hashlib.sha256(out).hexdigest(),size=len(out))
    if report['preview']:return report
    target_dir=WORK/'挂点' if level_copy else EXPORT
    target=checked_path(r.get('out') or target_dir/(filename(path.stem+' · '+label)+suffix),{suffix},write=True)
    if level_copy and not target.is_relative_to(WORK):
        raise ValueError('GIL 挂点转换只另存到当前工作区')
    if target==path or target.exists() and target.samefile(path):
        raise ValueError('拆件只另存副本，不能覆盖源文件')
    target=available(target)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('源文件已变化，请重新预演')
    atomic_write(target,out,replace=False)
    if target.read_bytes()!=out:
        raise ValueError('另存后文件回读不符，请保留原件')
    return dict(report,path=str(target),written=True)
