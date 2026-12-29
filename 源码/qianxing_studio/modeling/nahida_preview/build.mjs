// Native Node 24 strip-only build. No package installation or network.
import {stripTypeScriptTypes} from 'node:module'
import {readFileSync,writeFileSync} from 'node:fs'
for (const key of ['genshinSky','genshinPost','scene-effects','rockMaterials','fillMaterials']) {
 const ts=readFileSync(new URL('./source/'+key+'.ts',import.meta.url),'utf8')
 const raw=stripTypeScriptTypes(ts,{mode:'strip'})
 const js=raw.replace(/^export \{ GLTFExporter \} from .+$/m,'')
    // Blender material names also contain "Grass" on non-moving terrain.
    .replace('return (m.alphaTest > 0 && !!m.map)', 'if (m.userData?.staticSurface) return false\n  return (m.alphaTest > 0 && !!m.map)')
    .replaceAll("from './genshinSky'","from 'gs-sky'")
    .replaceAll("from './rockMaterials'","from 'gs-rock'")
    .replaceAll("from 'three/addons/loaders/GLTFLoader.js'","from 'gs-loader'")
 writeFileSync(new URL('./'+key+'.js',import.meta.url),js)
}
