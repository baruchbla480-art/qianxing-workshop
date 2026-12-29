// 只连标准输入输出。相邻的六个 .js 文件逐字复用拆件 11f13de640d1，GPL-3.0，见 LICENSE.txt。
import {GiaSession} from './gia-splitter.js'
import {GilSession} from './gil-splitter.js'
import {attachments,giaPrefabIds} from './attachments.mjs'
// 千星 MCP 70470757d6fc src/scene 两个 MIT 原文件，无连接或文件系统操作。
import {inspectEntities} from './inspect.mjs'
import {fields} from './wire.mjs'

function ensure(condition, why) {
    if (!condition) throw new Error(why)
}
function roots(s, gil) {
    const entries=gil ? s.objects({parentsOnly:false}) : s.models
    const seen=new Set()
    return entries.map(r=>{
        const guid=gil ? r.id : r.guid
        ensure(Number.isSafeInteger(guid)&&guid>=0&&guid<=4294967295&&!seen.has(guid),'根编号重复或缺失')
        seen.add(guid)
        const {name,count,isGroup,memberCount,hasGraph,prefabId,groupId}=r
        return {guid,name,count,isGroup,memberCount,hasGraph,prefabId,groupId}
    })
}
function rows(s,gil,id,group) {
    const data=group ? s.groupMembers(id) : s.decorations(id)
    const points=group ? s.groupMemberPoints(id) : s.decorationPoints(id)
    return data.map((item,i)=>({...item,...points[i],guid:gil?item.id:item.guid}))
}
function page(s,gil,o) {
    const all=roots(s,gil)
    const i=all.findIndex(r=>r.guid===o.root)
    const offset=o.offset??0
    const list=i<0 ? [] : rows(s,gil,gil?o.root:i,all[i].isGroup)
    return {root_count:all.length,roots:i<0?all.slice(offset,offset+100):[all[i]],
            rows:list.slice(offset,offset+100),row_count:list.length,offset}
}
function inspectLevel(s,o) {
    const entries=inspectEntities(s.container.payload)
    const seen=new Map(entries.map(e=>[e.id,e]))
    ensure(seen.size===entries.length&&entries.length===s.level.objects.length,'场景实体编号或数量不符')
    const index=roots(s,true)
    const objects=index.map(r=>({...r,...seen.get(r.guid)}))
    const prefabs=[]
    for(const container of fields(s.container.payload).filter(f=>f.id===4&&f.wire===2)){
        for(const f of fields(container.data).filter(f=>f.id===1&&f.wire===2)){
            const guid=fields(f.data).find(f=>f.id===1&&f.wire===0)?.value
            if(guid!=null)prefabs.push({guid:Number(guid),name:'预制件',prefab:true})
        }
    }
    const offset=o.offset??0
    const all=objects.concat(prefabs)
    if(o.root!=null&&seen.has(o.root)){
        const visible=page(s,true,o)
        visible.roots=[objects.find(e=>e.guid===o.root)]
        return visible
    }
    const selected=o.root==null?all.slice(offset,offset+100):prefabs.filter(e=>e.guid===o.root)
    ensure(o.root==null||selected.length,'指定编号不存在')
    return {roots:selected,rows:[],root_count:all.length,row_count:0,offset,
            entity_count:entries.length,prefab_count:prefabs.length,
            graph_mounts:entries.reduce((n,e)=>n+e.graphMounts.length,0)}
}
async function run(gil,o,bytes) {
    const mode=o.mode??'list'
    if(mode==='attachments'||mode==='attachment_add')return attachments(bytes,o,gil)
    const s=gil?new GilSession(bytes):new GiaSession(bytes)
    if(mode==='list'&&gil)return [inspectLevel(s,o),null]
    const all=roots(s,gil)
    const byId=new Map(all.map((r,i)=>[r.guid,gil?r.guid:i]))
    const id=byId.get(o.root), target=byId.get(o.target)
    const ids=o.ids??[]
    const picked=new Set(ids)
    ensure(ids.length===picked.size,'编号重复')
    if(o.root!=null)ensure(id!=null,'源根编号不存在')
    if(mode==='list'){
        const info=page(s,false,o), refs=giaPrefabIds(bytes)
        for(const row of info.roots)if(refs.has(row.guid))row.prefabId=refs.get(row.guid)
        return [info,null]
    }
    let summary={mode}, output=null, asGil=gil
    if(mode==='select'||mode==='to_gia'){
        ensure(ids.length&&ids.every(k=>byId.has(k)),'请列出有效根编号')
        if(gil){
            const p=s.planGiaExport(ids)
            ensure(!p.skipped.length&&!p.warnings.some(x=>x.code!=='memberStandalone'),'导出有缺失预制件、节点图或装饰，停止另存')
            const {decorations,prefabs,members,graphs,warnings}=p
            Object.assign(summary,{decorations,prefabs,members,graphs,warnings})
            output=s.buildGiaExport(p,{name:o.name??'拆件',timestamp:o.timestamp})
            asGil=false
        }else{
            output=s.serialize(ids.map(k=>s.models[byId.get(k)].uid))
        }
    }else if(mode==='extract'){
        ensure((id!=null)!==!!ids.length,'提取用一个根或一组装饰编号，二选一')
        const removeParent=o.remove_parent??false
        const {plan,removal}=s.planExtraction({mode:ids.length?'decos':'parents',
            selectedParentIds:[id],onlyDecoIds:picked,removeParent})
        const actual=new Set(plan.entries.map(e=>e.deco.id))
        ensure(!plan.errors.length&&!plan.warnings.some(w=>w.code==='decoOtherParent')&&actual.size&&actual.size===plan.entries.length&&
            (ids.length?ids.every(k=>actual.has(k)):actual.size===s.level.objectById(id).decorationIds.length),
            '提取失败，编号、父级、变换或缩放无效 '+JSON.stringify(plan.errors.slice(0,3)))
        const a=await s.applyExtraction({plan,removal,label:'提取',collision:o.collision,removeParent})
        const registry=new Set(s.level.registryWorldGroups().flatMap(g=>g.ids))
        ensure(a.created.every(c=>registry.has(c.id)),'新物件缺少登记，未另存')
        Object.assign(summary,a,{warnings:[...plan.warnings,...removal.warnings]})
    }else{
        ensure(id!=null,'需要指定源根编号')
        const entry=all.find(r=>r.guid===o.root)
        const items=rows(s,gil,id,entry.isGroup)
        const idx=items.flatMap((r,i)=>picked.has(r.guid)?[i]:[])
        ensure(idx.length===ids.length&&ids.every(k=>items.some(r=>r.guid===k)),'选择的编号不属于指定根')
        ensure(items.length===(entry.isGroup?entry.memberCount:entry.count),'根或成员列表不完整')
        summary.count=idx.length
        if(mode==='ungroup'){
            ensure(entry.isGroup,'指定的根不是实体组')
            const result=s.ungroup(id,ids.length?ids:null)
            Object.assign(summary,{count:result.count,removedGroup:result.removedGroup})
        } else {
            ensure(!entry.isGroup,'请先解除实体组后操作成员')
            ensure(idx.length||(mode==='rename'&&!gil),'请选择装饰编号')
            let changed
            if(mode==='order'){
                ensure(o.index<=items.length-idx.length,'插入位置超出剩余列表')
                const move=gil?s.reorderDecorations(id,idx,o.index):s.moveDecorations(id,idx,o.index)
                changed=move?.changed
            }else if(mode==='move'){
                ensure(target!=null&&target!==id&&!all.find(r=>r.guid===o.target).isGroup,'目标根无效')
                changed=gil?s.moveDecorationsToParent(id,idx,target):s.moveDecorationsToModel(id,idx,target)
            }else if(mode==='rename'){
                changed=gil?s.renameDecorations(ids,o.name):idx.length?s.renameDecorationsBulk(id,idx,o.name):s.renameModel(id,o.name)
            }else if(mode==='split'){
                const added=s.splitModel(id,idx)
                if(o.name)s.renameModel(added,o.name)
                summary.created=s.models[added].guid
                changed=true
            }
            ensure(changed,'参数错误或操作没有产生变化')
        }
    }
    output??=s.serialize()
    const loaded=asGil?new GilSession(output):new GiaSession(output)
    const after=page(loaded,asGil,{root:o.root})
    ensure(after.root_count||mode==='ungroup','重新读取没有物件')
    if(!!summary.created&&mode==='split'){
        const row=page(loaded,false,{root:summary.created})
        ensure(row.row_count===ids.length,'拆出件数回读不符')
    }
    if(mode==='extract')ensure(summary.created.every(c=>loaded.level.objectById(c.id)),'提取物件回读不符')
    return [{...after,summary},output]
}
try{
    const chunks=[]
    for await(const chunk of process.stdin)chunks.push(chunk)
    const data=Buffer.concat(chunks), cut=data.indexOf(10)
    const {gil,options}=JSON.parse(data.subarray(0,cut).toString('utf8'))
    const [info,out]=await run(gil,options,new Uint8Array(data.subarray(cut+1)))
    process.stdout.write(JSON.stringify(info)+'\n')
    if(out)process.stdout.write(out)
}catch(error){
    process.stderr.write(String(error.message).slice(0,800))
    process.exitCode=1
}
