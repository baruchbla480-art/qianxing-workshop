// BVH channels are intrinsic and declared in file order. No filesystem access.
import * as T from 'three'
export class BVHLoader {
  parse(text) {
    const tokens=text.match(/[^\s{}]+|[{}]/g)||[]
    let i=0
    function must(ok){if(!ok) throw Error('BVH 格式错误，位置 '+i)}
    const take=()=>tokens[i++]
    function expect(x){must(take()===x)}
    function number(){const v=Number(take());must(Number.isFinite(v));return v}
    const rows=[],names=new Set()
    function read(parent) {
      const b=new T.Bone()
      b.name=take()
      must(b.name&&!names.has(b.name)&&rows.length<1024)
      names.add(b.name)
      if(parent)parent.add(b)
      expect('{');expect('OFFSET')
      b.position.set(number(),number(),number())
      expect('CHANNELS')
      const n=number();must(Number.isInteger(n)&&n>=0&&n<=6)
      const channels=Array.from({length:n},take)
      must(channels.every(k=>/^[XYZ](position|rotation)$/.test(k)))
      rows.push({b,channels,pos:[],rot:[]})
      while(tokens[i]==='JOINT'){i++;read(b)}
      if(tokens[i]==='End'){
        i++;expect('Site');expect('{');expect('OFFSET')
        number();number();number();expect('}')
      }
      expect('}')
    }
    expect('HIERARCHY');expect('ROOT');read(null)
    expect('MOTION');expect('Frames:')
    const frames=number()
    expect('Frame');expect('Time:')
    const dt=number()
    must(Number.isInteger(frames)&&frames>1&&dt>0&&frames*dt<3601&&frames*rows.length<=1000000)
    const times=Array.from({length:frames},(_,j)=>j*dt)
    for(const t of times)for(const r of rows){
      const p=r.b.position.clone(),q=new T.Quaternion()
      for(const key of r.channels){
        const value=number(),axis='XYZ'.indexOf(key[0])
        if(key.endsWith('position'))p.setComponent(axis,p.getComponent(axis)+value)
        else q.multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3().setComponent(axis,1),value*Math.PI/180))
      }
      r.pos.push(...p.toArray());r.rot.push(...q.toArray())
    }
    must(i===tokens.length)
    const tracks=rows.flatMap(({b,pos,rot})=>[new T.VectorKeyframeTrack(b.name+'.position',times,pos),new T.QuaternionKeyframeTrack(b.name+'.quaternion',times,rot)])
    return {skeleton:{bones:rows.map(r=>r.b)},clip:new T.AnimationClip('BVH',-1,tracks)}
  }
}
