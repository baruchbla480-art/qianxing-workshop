// Full port of openGil 0160122a290a91c3ce9602171d9024828932335a
// src/ops/attachment_from_decoration_ops.cpp, attachment_ops.cpp and src/core/wire.cpp.
// MIT, Copyright (c) 2026 yang999876. See openGil-MIT.txt.
// GIL 和 GIA 共用装饰推导、两组挂点表和实例选择。这里不接收路径，只返回内存里的副本。
import {parseGilContainer,buildGilContainer,parseMessage,encodeMessage,
    fieldVarint,fieldVarintBig,fieldF32,fieldString,msgField,stringField,varintField,f32Field} from './gil/gil.js'

const is=(field,n,wire=2)=>field.num===n && field.wire===wire
const first=(fields,n,wire=2)=>fields.find(f=>is(f,n,wire))
const sub=field=>parseMessage(field.raw)
const round6=x=>Math.sign(x)*Math.round(Math.abs(x)*1e6)/1e6

// 同名父字段是重复组件，按原文件次序找第一条完整路径（包括空串和零）。
function at(fields,wire,keys,depth=0){
    if(depth===keys.length-1)return first(fields,keys[depth],wire)
    for(const field of fields){
        if(!is(field,keys[depth]))continue
        let next
        try{next=sub(field)}catch{continue}
        const hit=at(next,wire,keys,depth+1)
        if(hit)return hit
    }
}
function num(fields,...keys){
    const f=at(fields,0,keys)
    return f && fieldVarint(f)
}
function identity(fields,...path){
    const f=path.length?at(fields,0,path):first(fields,1,0)
    return f && fieldVarintBig(f)
}
function text(fields,...keys){
    const f=at(fields,2,keys)
    return f && fieldString(f)
}
function coord(fields,...keys){
    const f=at(fields,5,keys), value=f?fieldF32(f):0
    if(!Number.isFinite(value))throw new Error('挂点变换无效')
    return round6(value)
}

// parseMessage 的 raw 是原消息的视图，只重编码变化的字段及其父级长度。
// 原样保留未选中的物件、未知字段、顺序和未规范化编码。
function rewrite(raw,fields,updates,append=[]){
    if(!updates.size && !append.length)return raw
    const parts=[]
    let start=0,previousEnd=0
    for(const field of fields){
        const end=field.raw.byteOffset+field.raw.byteLength-raw.byteOffset
        if(updates.has(field)){
            parts.push(raw.subarray(start,previousEnd),encodeMessage([msgField(field.num,updates.get(field))]))
            start=end
        }
        previousEnd=end
    }
    parts.push(raw.subarray(start))
    if(append.length)parts.push(encodeMessage(append))
    return Buffer.concat(parts)
}

function markers(decorations,prefabId){
    const found=new Map()
    for(const record of decorations){
        const fields=parseMessage(record.raw)
        if(num(fields,4,50,502)!==prefabId)continue
        const name=text(fields,4,11,1)
        if((name!=='Head' && name!=='LElbow')||found.has(name))continue
        found.set(name,{x:coord(fields,5,11,1,1),y:coord(fields,5,11,1,2),
            rotZ:coord(fields,5,11,2,3),scaleY:coord(fields,5,11,3,2)})
        if(found.size===2)break
    }
    const head=found.get('Head'),elbow=found.get('LElbow')
    if(!head || !elbow)throw new Error('该预制件需要名为 Head 和 LElbow 的装饰，缺少 '+(!head&&!elbow?'两件':!head?'Head':'LElbow'))
    return {head,elbow}
}

function derive(prefab,decorations,prefabId){
    const {head,elbow}=markers(decorations,prefabId)
    const used=new Set()
    let right
    for(const box of prefab){
        if(!is(box,7))continue
        const wrapper=sub(box)
        if(num(wrapper,1)!==11)continue
        const table=first(wrapper,21)
        if(!table)break
        for(const cell of sub(table)){
            if(!is(cell,1))continue
            const item=sub(cell)
            if(!right && text(item,1)==='右手')right=item
            const match=/^自定义挂接点([0-9]+)$/.exec(text(item,505)??'')
            if(!match)continue
            const index=Number(match[1])
            if(index>2147483647)throw new Error('自定义挂接点编号超过原工具的整数范围')
            used.add(index)
        }
    }
    let index=1
    function display(){
        while(used.has(index))++index
        return '自定义挂接点'+index++
    }
    const angle=elbow.rotZ*Math.PI/180, length=elbow.scaleY*5
    return [
        {name:'左手',display:display(),x:round6(-elbow.x+Math.sin(angle)*length),
            y:round6(elbow.y+Math.cos(angle)*length),rx:coord(right??[],3,1),ry:round6(-coord(right??[],3,2))},
        {name:'头',display:display(),x:round6(head.x),y:round6(head.y),rx:0,ry:0}]
}

// attachment add 的单点参数对应 CLI，specs 则沿用 openGil Python 绑定的字段和默认值。
// 手填值直到写进两个表时才转 float32，不走装饰换算、镜像或六位小数取整。
function specified(o){
    const inputs=o.specs??[{name:o.name,display_name:o.display_name,x:o.pos_x,y:o.pos_y,
        rot_x:o.rot_x,rot_y:o.rot_y}]
    if(!Array.isArray(inputs)||!inputs.length)throw new Error('至少填写一个挂点')
    return inputs.map(({name,display_name,x=0,y=0,rot_x:rx=0,rot_y:ry=0})=>{
        const display=o.specs && display_name===undefined?name:display_name
        if(typeof name!=='string'||!name.length)throw new Error('缺少挂点名称')
        if(typeof display!=='string'||!display.length)throw new Error('缺少挂点显示名')
        if(![x,y,rx,ry].every(Number.isFinite))throw new Error('挂点位置和角度必须是有限数值')
        return {name,display,x,y,rx,ry}
    })
}

function vector2(n,x,y){
    if(!Number.isFinite(Math.fround(x)) || !Number.isFinite(Math.fround(y)))throw new Error('挂点坐标超出单精度范围')
    return msgField(n,[...(x?[f32Field(1,x)]:[]),...(y?[f32Field(2,y)]:[])])
}
function attachment({name,display,x,y,rx,ry},key){
    return msgField(key,[stringField(1,name),vector2(2,x,y),vector2(3,rx,ry),
        ...(key===501?[varintField(501,1001)]:[]),stringField(502,name),varintField(504,1),stringField(505,display)])
}

// 原来的 21 表用重复字段 1，启用的 32 设备表用重复字段 501。
// 同名只更新第一项，保留后续同名项和其它数据。
function updateTable(raw,key,specs){
    const items=parseMessage(raw), changes=new Map(), added=[]
    for(const spec of specs){
        const data=attachment(spec,key)
        const old=items.find(item=>is(item,key) && text(sub(item),1)===spec.name)
        if(old)changes.set(old,data.raw)
        else added.push(data)
    }
    return rewrite(raw,items,changes,added)
}

function mount(record,slot,specs,gil){
    const fields=parseMessage(record.raw), changes=new Map(), added=[]
    for(const [fieldNo,kind,table,key] of [[slot,11,21,1],[slot+1,21,32,501]]){
        let box,wrapper,disabled=false
        for(const f of fields){
            if(!is(f,fieldNo))continue
            const block=sub(f)
            if(num(block,1)!==kind)continue
            if(kind===21 && num(block,2)!==1){disabled=true;continue}
            box=f
            wrapper=block
            break
        }
        // GIL 必须已有原程序要求的两层容器。工坊新导出的 GIA 则按需补齐可选组件。
        // 显式关闭的挂点设备保持不动，不在旁边再建一个冲突设备。
        if(!box){
            if(gil || disabled)throw new Error('未找到可用的挂点组件 '+fieldNo+'/'+kind)
            added.push(msgField(fieldNo,[varintField(1,kind),...(kind===21?[varintField(2,1)]:[]),
                msgField(table,updateTable(new Uint8Array(),key,specs))]))
            continue
        }
        const cell=first(wrapper,table)
        if(!cell && gil)throw new Error('缺少挂点表 '+table)
        const content=updateTable(cell?.raw??new Uint8Array(),key,specs)
        changes.set(box,cell?rewrite(box.raw,wrapper,new Map([[cell,content]])):
            rewrite(box.raw,wrapper,new Map(),[msgField(table,content)]))
    }
    record.write(rewrite(record.raw,fields,changes,added))
}

// 对应原版 find_scene_entries 和 replace_scene_entries。显式给 object_id 时按实例编号选择，
// 否则按 2.1 中的模板编号选择。第二步按选出的实例编号写回，保留所有未选中的条目。
function convert(prefabs,scene,decorations,o,gil){
    const manual=o.mode==='attachment_add', prefabId=BigInt(o.root)
    const prefab=prefabs.find(row=>identity(parseMessage(row.raw))===prefabId)
    // 仅包含实例的 GIA 可能引用外置模板。此时只允许给实际引用该模板的实例写挂点。
    if(!prefab&&(gil||!manual))throw new Error('找不到预制件 '+o.root+'，请使用预制件编号')
    const specs=manual?specified(o):derive(parseMessage(prefab.raw),decorations,o.root)
    // 原件按顺序逐次插入或覆盖。同批同名保留第一次的位置，最后一组值生效。
    const values=[...new Map(specs.map(point=>[point.name,point])).values()]
    if(prefab)mount(prefab,7,values,gil)
    const ids=new Set(), warnings=[]
    let count=0
    for(const record of scene){
        const fields=parseMessage(record.raw)
        const id=identity(fields), reference=identity(fields,2,1)
        if(o.target!=null ? id!==BigInt(o.target) : reference!==prefabId)continue
        if(!prefab && reference!==prefabId)throw new Error('GIA 未带该预制件，指定实例也没有引用它')
        if(o.target!=null && reference!==prefabId)
            warnings.push('指定实例 '+o.target+' 没有引用预制件 '+o.root+'，按指定实例编号生成挂点')
        if(id!==undefined)ids.add(id)
        ++count
    }
    if(!count && (gil || o.target!=null || !prefab))throw new Error('没有找到对应的场景实例')
    if(!prefab)warnings.push('GIA 未带预制件 '+o.root+'，仅更新文件内的实例')
    for(const record of scene){
        if(ids.has(identity(parseMessage(record.raw))))mount(record,6,values,gil)
    }
    // 原件的 names 逐条记录输入。预演列表只展示真正写入的最后一组坐标。
    return {specs:values,names:specs.map(p=>p.name),count,warnings,prefabUpdated:!!prefab}
}

function gilSections(root,o,changes){
    function section(number){
        const top=first(root,number)
        if(!top)throw new Error('缺少 GIL 挂点所需的段 '+number)
        const fields=sub(top), updates=new Map()
        const rows=[]
        for(const entry of fields){
            if(is(entry,1))rows.push({raw:entry.raw,write:value=>updates.set(entry,value)})
        }
        return {rows,save:()=>changes.set(top,rewrite(top.raw,fields,updates))}
    }
    const library=section(4), placed=section(8)
    const decorations=o.mode==='attachment_add'?[]:section(27).rows
    const info=convert(library.rows,placed.rows,decorations,o,true)
    library.save()
    placed.save()
    return info
}

// GIA 的顶层 1、2 分别装主资产和依赖。类型 1 / 3 / 28 中的 11.1 / 12.1 / 21.1
// 恰好对应 GIL 的预制件、实例和装饰正文。主资产也可以是尚未放置的独立预制件。
function giaAssets(root,o,changes){
    const prefabs=[],scene=[],decorations=[]
    for(const entry of root){
        if(!is(entry,1) && !is(entry,2))continue
        const asset=sub(entry), type=num(asset,5)
        if(type!==1 && type!==3 && type!==28)continue
        if(type===28 && o.mode==='attachment_add')continue
        const wrapper=first(asset,type===1?11:type===3?12:21)
        const body=wrapper && first(sub(wrapper),1)
        if(!body)throw new Error('GIA 资产缺少正文，类型 '+type)
        if(type===28){decorations.push(body);continue}
        const outer=identity(asset,1,4),inner=identity(sub(body))
        if(inner===undefined || (outer!==undefined && outer!==inner))throw new Error('GIA 物件内外编号缺失或不符')
        const rows=type===1?prefabs:scene
        rows.push({raw:body.raw,write(value){
            const shell=sub(wrapper), slot=first(shell,1)
            const edited=rewrite(wrapper.raw,shell,new Map([[slot,value]]))
            changes.set(entry,rewrite(entry.raw,asset,new Map([[wrapper,edited]])))
        }})
    }
    return convert(prefabs,scene,decorations,o,false)
}
function envelope(bytes,gil){
    if(gil)return parseGilContainer(bytes)
    const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
    if(bytes.length<24 || view.getUint32(0)!==bytes.length-4 || view.getUint32(4)!==1 ||
       view.getUint32(8)!==806 || view.getUint32(12)!==3 || view.getUint32(16)!==bytes.length-24 ||
       view.getUint32(bytes.length-4)!==0x679)throw new Error('GIA 文件头、尾标或长度有误')
    return {head:bytes.subarray(4,16),payload:bytes.subarray(20,-4),suffix:bytes.subarray(-4)}
}

// 拆件原程序的 GIA 列表只给实例号。把实例引用的预制件号也列出来，供 root 使用。
export function giaPrefabIds(bytes){
    const refs=new Map()
    for(const entry of parseMessage(envelope(bytes,false).payload)){
        if(!is(entry,1))continue
        const asset=sub(entry)
        if(num(asset,5)!==3)continue
        const id=num(asset,12,1,1),ref=identity(asset,12,1,2,1)
        if(id!==undefined&&ref!==undefined)refs.set(id,ref>BigInt(Number.MAX_SAFE_INTEGER)?String(ref):Number(ref))
    }
    return refs
}

export function attachments(bytes,o,gil=true){
    const {head,payload,suffix}=envelope(bytes,gil)
    const root=parseMessage(payload), changes=new Map()
    const {specs,names,count,warnings,prefabUpdated}=gil?gilSections(root,o,changes):giaAssets(root,o,changes)
    // 两种容器的长度字段位置相同，保留各自的头标、类型和尾标。
    const out=buildGilContainer(head,rewrite(payload,root,changes),suffix)
    const reread=parseMessage(envelope(out,gil).payload)
    if(reread.length!==root.length)throw new Error('挂点回读时资产数变化')
    for(let i=0;i<root.length;i++){
        const original=root[i], check=reread[i]
        const expected=changes.get(original)??original.raw
        if(check.num!==original.num || check.wire!==original.wire ||
           !Buffer.from(expected.buffer,expected.byteOffset,expected.byteLength).equals(check.raw))
            throw new Error('挂点回读不符，字段 '+original.num)
    }
    const fields=[...new Set([...changes.keys()].map(f=>f.num))].sort((a,b)=>a-b)
    const manual=o.mode==='attachment_add'
    const summary={mode:manual?'attachment_add':'attachments',count,fields,
        kind:manual?'attachmentAdd':'attachmentFromDecoration',prefabId:o.root,
        objectId:o.target??null,sceneInstanceCount:count,names,changedTopFields:fields,warnings}
    if(manual)summary.prefabUpdated=prefabUpdated
    return [{summary,roots:[{guid:o.root}],rows:specs},out]
}
