// 2026-12-28. Corresponding source: HarukaTea/Nahida-GIAStudio 59216889c06b,
// frontend/src/three/{scene-effects,genshinSky,genshinPost,rockMaterials,fillMaterials,modelLibrary}.ts (GPL-3.0).
// Blender snapshot, offline module graph and controls by 千星工坊. Three.js r180 (MIT).
import * as THREE from 'three'
import {GLTFLoader} from 'gs-loader'
import {OrbitControls} from 'gs-orbit'
import {viewportShading,lampGlow} from 'gs-effects'
import {genshinLooks} from 'gs-sky'
import {genshinPost} from 'gs-post'
import {applyRockMaterial} from 'gs-rock'
import {getFillMaterialTextures} from 'gs-fill'

// Keep the GLB's own UVs. A bare primitive uses one metre per repeat on each major face.
function fillUV(mesh){
  if(mesh.geometry.attributes.uv)return
  const g=mesh.geometry.index?mesh.geometry.toNonIndexed():mesh.geometry.clone()
  const p=g.attributes.position, uv=new Float32Array(p.count*2)
  const a=new THREE.Vector3(),b=new THREE.Vector3(),c=new THREE.Vector3()
  for(let i=0;i<p.count;i+=3){
    a.fromBufferAttribute(p,i)
    b.fromBufferAttribute(p,i+1).sub(a)
    c.fromBufferAttribute(p,i+2).sub(a)
    b.cross(c)
    const x=Math.abs(b.x),y=Math.abs(b.y),z=Math.abs(b.z)
    const side=x>=y&&x>=z,top=!side&&y>=z
    for(let j=i;j<i+3;j++){
      uv[2*j]=side?p.getZ(j):p.getX(j)
      uv[2*j+1]=top?p.getZ(j):p.getY(j)
    }
  }
  g.setAttribute('uv',new THREE.BufferAttribute(uv,2))
  mesh.geometry=g
}

// Adapted from Nahida modelLibrary.ts customizeMaterials. f4 means tint coverage in the workshop.
const tints=new Map()
function tintMap(map,color,amount){
  const key=map.uuid+':'+color+':'+amount
  if(!tints.has(key)){
    const canvas=document.createElement('canvas')
    canvas.width=map.image.width
    canvas.height=map.image.height
    const ctx=canvas.getContext('2d')
    ctx.drawImage(map.image,0,0)
    ctx.globalAlpha=amount
    ctx.fillStyle=color
    ctx.fillRect(0,0,canvas.width,canvas.height)
    const tinted=new THREE.CanvasTexture(canvas)
    tinted.wrapS=map.wrapS
    tinted.wrapT=map.wrapT
    tinted.colorSpace=map.colorSpace
    tints.set(key,tinted)
  }
  return tints.get(key)
}
function fillMaterial(original,s){
  const preset=getFillMaterialTextures(s.fill_material)
  if(!preset)throw new Error('不支持的填充材质 '+s.fill_material)
  const m=original.isMeshStandardMaterial?original.clone():new THREE.MeshStandardMaterial({side:original.side})
  delete m.userData.rockMaterial
  m.normalMap=m.metalnessMap=null
  m.vertexColors=false
  m.map=preset.map
  m.bumpMap=preset.bumpMap
  m.bumpScale=preset.bumpScale
  m.emissiveMap=preset.emissiveMap??null
  m.roughnessMap=preset.roughnessMap??null
  m.color.set(preset.color)
  m.emissive.set(preset.emissive)
  m.emissiveIntensity=preset.emissiveIntensity
  m.roughness=preset.roughness
  m.metalness=preset.metalness
  m.envMapIntensity=1.25
  if(s.custom_color_enabled){
    const f=(s.color_strength??100)/100
    if(s.blend_mode===6701)m.color.multiply(new THREE.Color(1,1,1).lerp(new THREE.Color(s.color),f))
    else if(f>=1){m.map=null;m.color.set(s.color)}
    else if(f>0)m.map=tintMap(m.map,s.color,f)
  }
  if(s.custom_finish_enabled){
    const add=s.finish_mode===6721
    if(!add)m.roughnessMap=null
    m.metalness=Math.min(1,(add?m.metalness:0)+(s.metallic??0)/100)
    m.roughness=Math.max(0,(add?m.roughness:1)-(s.smoothness??0)/100)
    m.envMapIntensity=1.4
    m.userData.customFinish=true
  }
  m.needsUpdate=true
  return m
}

function workshopLights(lighting){
  const group=new THREE.Group()
  for(const row of lighting.lights||[]){
    if(row.energy<=0)continue
    const light=row.kind==='SPOT'?new THREE.SpotLight():new THREE.PointLight()
    light.position.fromArray(row.position)
    light.color.fromArray(row.color)
    light.distance=row.distance
    // Preview calibration only. Stored energy stays in Blender watts.
    light.power=row.energy
    if(light.isSpotLight){
      light.angle=row.angle
      light.target.position.fromArray(row.direction).add(light.position)
      group.add(light.target)
    }
    group.add(light)
  }
  return group
}

async function start() {
  const {flags,options,lighting}=JSON.parse(new TextDecoder().decode(decode('__QX_FLAGS__')))
  const canvas=document.querySelector('canvas')
  const renderer=new THREE.WebGLRenderer({canvas,antialias:true,alpha:false})
  renderer.debug.onShaderError=(gl,program,vs,fs)=>{
    throw new Error([gl.getProgramInfoLog(program),gl.getShaderInfoLog(vs),gl.getShaderInfoLog(fs)].join('\n'))
  }
  const camera=new THREE.PerspectiveCamera(42,1,.02,1500)
  const scene=new THREE.Scene()
  const lamps=new THREE.Group()
  const bound=workshopLights(lighting)
  scene.add(lamps,bound)
  const shading=viewportShading(renderer,scene,lamps)
  const loader=new GLTFLoader()
  const gltf=await loader.parseAsync(decode(document.getElementById('model').textContent).buffer,'')
  document.getElementById('model').remove()
  const model=gltf.scene
  scene.add(model)
  const bounds=new THREE.Box3().setFromObject(model)
  if(bounds.isEmpty()) throw new Error('场景里没有可见几何')
  const orbit=new OrbitControls(camera,canvas)
  let moving=false,dirty=true,lastInteraction=-Infinity,dynamic=false
  function invalidate(){dirty=true}
  orbit.addEventListener('start',()=>{moving=true;dirty=true})
  orbit.addEventListener('end',()=>{moving=false;dirty=true})
  orbit.addEventListener('change',()=>{dirty=true;lastInteraction=performance.now()})
  window.addEventListener('resize',invalidate)
  document.addEventListener('visibilitychange',invalidate)
  const center=bounds.getCenter(new THREE.Vector3())
  const radius=Math.max(.01,bounds.getSize(new THREE.Vector3()).length()/2)
  function resize() {
    camera.aspect=innerWidth/innerHeight
    camera.near=Math.max(.001,radius/1000)
    camera.far=Math.max(300,radius*180)
    camera.updateProjectionMatrix()
    renderer.setPixelRatio(Math.min(1.5,devicePixelRatio))
    renderer.setSize(innerWidth,innerHeight,false)
  }
  window.addEventListener('resize',resize)
  resize()
  function home() {
    orbit.target.copy(center)
    const back=new THREE.Vector3(.77,.42,1).normalize()
    const right=new THREE.Vector3().crossVectors(camera.up,back).normalize()
    const up=new THREE.Vector3().crossVectors(back,right)
    const slope=Math.tan(THREE.MathUtils.degToRad(camera.fov/2))
    let distance=radius*.1
    for(const {x} of [bounds.min,bounds.max]) for(const {y} of [bounds.min,bounds.max]) for(const {z} of [bounds.min,bounds.max]){
      const offset=new THREE.Vector3(x,y,z).sub(center)
      const half=Math.max(Math.abs(offset.dot(right))/camera.aspect,Math.abs(offset.dot(up)))
      distance=Math.max(distance,offset.dot(back)+half/slope)
    }
    camera.position.copy(back).multiplyScalar(distance*1.08).add(center)
    orbit.maxDistance=radius*65
    orbit.update()
  }
  home()
  const directions={right:[1,0,0],left:[-1,0,0],top:[0,1,0],bottom:[0,-1,0],front:[0,0,1],back:[0,0,-1],iso:[1,.8,1]}
  function snapView(view){
    const distance=camera.position.distanceTo(orbit.target)
    camera.position.fromArray(directions[view]).normalize().multiplyScalar(distance).add(orbit.target)
    camera.lookAt(orbit.target)
    orbit.update()
    camera.updateMatrixWorld()
  }
  if(directions[options.view]) snapView(options.view)
  const lens={lookdev:'studio',color:'object',xray:false,cavity:true,...options}
  const lights=[]
  const drawn=[]
  for(const node of model.children){
    const label=node.userData.name||node.name
    const info=flags[label]||{}
    if(/灯|lamp|lantern|_Light_/i.test(label+' '+(info.internal||''))) lights.push(node)
    node.traverse(mesh=>{
      if(!mesh.isMesh) return
      if(info.fill){
        fillUV(mesh)
        const one=m=>fillMaterial(m,info.fill)
        mesh.material=Array.isArray(mesh.material)?mesh.material.map(one):one(mesh.material)
      }
      const water=/千星地形·Water|水体|WaterObject/.test(label+' '+(info.internal||''))
      for(const mat of Array.isArray(mesh.material)?mesh.material:[mesh.material]){
        if(water) mat.userData.water=true
        if(!info.fill && info.rock && Object.keys(info.rock).length) applyRockMaterial(mat,info.rock)
        if(water||label.startsWith('千星地形·')||(/_Build_|_Light_|_Tent_|_Stone_/i.test(info.internal||'')&&!/leaf|grass|vine|flower/i.test(mat.name)))
          mat.userData.staticSurface=true
      }
      drawn.push({mesh,water,label:info.category||label})
    })
  }
  let post=null
  function update() {
    dirty=true
    for(const el of document.querySelectorAll('input[data-key]')){
      const k=el.dataset.key
      el.parentElement.hidden=k==='xray' ? lens.mode!=='wireframe'
        : k==='shadows' ? !['rendered','toon'].includes(lens.mode) : lens.mode!=='toon'
    }
    document.querySelector('[data-key=preset]').hidden=!['rendered','toon'].includes(lens.mode)
    for(const {mesh,water,label} of drawn) shading.apply(mesh,lens,{layer:label},water)
    shading.illuminate(lens,lens.preset,bounds)
    for(const {mesh,water} of drawn){
      if(!water) continue
      for(const material of Array.isArray(mesh.material)?mesh.material:[mesh.material]){
        if(!material.isMeshStandardMaterial) continue
        material.envMap=lens.mode==='rendered'?scene.environment:null
        material.envMapIntensity=lens.mode==='rendered'&&lens.preset==='studio' ? 0 : lens.preset==='night' ? .28 : 1
        material.needsUpdate=true
      }
    }
    if(lens.mode==='toon'){
      post??=genshinPost(renderer,camera,shading.sky)
      post.options.outline=lens.outline
      post.options.bloom=lens.bloom
      post.setLook(genshinLooks[lens.preset],bounds.min.y)
    } else if(post){
      post.dispose()
      post=null
    }
    for(const g of [...lamps.children]){lamps.remove(g);g.userData.dispose()}
    bound.visible=lamps.visible
    if(lamps.visible) for(const ob of lights){
      const g=lampGlow(ob,lens.preset==='night',!lighting.sky&&!lighting.lights?.length&&lamps.children.length<4,post?3:1)
      if(g)lamps.add(g)
    }
    shading.invalidateShadow()
  }
  for(const elem of document.querySelectorAll('[data-key]')){
    const key=elem.dataset.key
    const attr=elem.type==='checkbox'?'checked':'value'
    elem[attr]=lens[key]
    elem.onchange=()=>{lens[key]=elem[attr];update()}
  }
  document.querySelector('[data-home]')?.addEventListener('click',home)
  window.addEventListener('keydown',event=>{
    if(event.ctrlKey||event.altKey||event.metaKey||event.target.matches('select,input')) return
    const view={1:'front',2:'back',3:'right',4:'left',5:'iso',7:'top',8:'bottom'}[event.key]
    if(view) snapView(view)
    if(event.key==='Home'){event.preventDefault();home()}
  })
  // The GLB is Y-up here. Report the picked point in Blender world coordinates.
  canvas.addEventListener('dblclick',event=>{
    const r=canvas.getBoundingClientRect()
    const ray=new THREE.Raycaster()
    ray.setFromCamera({x:2*(event.clientX-r.left)/r.width-1,y:1-2*(event.clientY-r.top)/r.height},camera)
    const hit=ray.intersectObject(model,true).find(h=>h.object.isMesh&&h.object.visible)
    if(!hit) return
    const point=hit.point
    const normal=hit.face.normal.clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld))
    let root=hit.object
    while(root.parent&&root.parent!==model) root=root.parent
    const name=root.userData.name||root.name
    canvas.dataset.surface=JSON.stringify({name,kind:name.startsWith('千星地形·')?'terrain':'node',
      point:[point.x,-point.z,point.y],normal:[normal.x,-normal.z,normal.y],canStand:Math.abs(normal.y)>=.5})
    orbit.target.copy(point)
    orbit.update()
    dirty=true
  })
  update()
  // StudioViewportEngine.ts:151-189. Downsample only while interacting with a heavy scene.
  let prev=0,triangles=0,emaFrameMs=16
  function frame(ms){
    if(document.hidden){requestAnimationFrame(frame);return}
    const interacting=orbit.update()||moving||performance.now()-lastInteraction<180
    if(post){
      if(interacting&&(triangles>220000||emaFrameMs>22)&&!dynamic){
        dynamic=true
        post.setDynamicScale(.75,true)
      } else if(!interacting&&dynamic){
        dynamic=false
        post.setDynamicScale(1,false)
        dirty=true
        shading.frame(camera,orbit.target,ms/1000,true)
      }
    } else dynamic=false
    if(!interacting&&!dirty&&(!post||ms-prev<33)){requestAnimationFrame(frame);return}
    if(interacting&&prev>0) emaFrameMs=.8*emaFrameMs+.2*Math.min(100,Math.max(4,ms-prev))
    prev=ms
    dirty=false
    shading.frame(camera,orbit.target,ms/1000)
    if(post)post.begin()
    renderer.render(scene,camera)
    triangles=renderer.info.render.triangles
    if(post) post.finish()
    document.getElementById('state').hidden=true
    document.body.dataset.ready='yes'
    requestAnimationFrame(frame)
  }
  frame(performance.now()+31)
}
start().catch(showError)
