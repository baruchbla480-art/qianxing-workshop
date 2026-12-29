// Blender 工坊共用的 Node 24 解析器。仅影响这个进程内 Pascal 目录下的导入。
// TypeScript 留作原始文本，由 Node 擦除类型。无 npm 安装、用户数据或网络访问。
import { registerHooks, stripTypeScriptTypes } from 'node:module'
import { statSync, readFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { join, relative, sep } from 'node:path'

const root = fileURLToPath(new URL('.', import.meta.url))
const inside = (file) => {
  const rel = relative(root, file)
  return rel !== '..' && !rel.startsWith('..' + sep) && !rel.includes(':')
}
const file = (item) => statSync(item, { throwIfNoEntry: false })?.isFile()
const link = (path) => ({ shortCircuit: true, url: pathToFileURL(path).href })

// 入口以各包 package.json 的 exports 为准。上游 dist/*.js 对应 src/*.ts。
const entries = new Map([
  ['zod', 'deps/zod/index.js'],
  ['dedent', 'deps/dedent/dist/dedent.mjs'],
  ['three', 'deps/three/build/three.module.js'],
  ['three/examples/jsm/utils/BufferGeometryUtils.js', 'deps/three/examples/jsm/utils/BufferGeometryUtils.js'],
  ['@pascal-app/core', 'core.mjs'],
])
const pkg = JSON.parse(readFileSync(join(root, 'packages/core/package.json'), 'utf8'))
for (const [id, value] of Object.entries(pkg.exports)) {
  const entry = value?.import ?? value?.default ?? value
  if (id.startsWith('./') && typeof entry === 'string' && /^\.\/dist\/.+\.js$/.test(entry)) {
    entries.set(pkg.name + id.slice(1), 'packages/core/src/' + entry.slice(7, -3) + '.ts')
  }
}

export const hook = registerHooks({
  load(url, context, nextLoad) {
    const entry = nextLoad(url, context)
    if (!url.startsWith('file:') || !url.endsWith('.ts') || !inside(fileURLToPath(url))) return entry
    // Node 的普通类型擦除不能处理构造器参数属性，保留其赋值语义。
    const source = entry.source.toString()
    if (/\bconstructor\s*\([^)]*\b(?:private|protected|public|readonly)\s+/s.test(source)) {
      return { format: 'module', source: stripTypeScriptTypes(source, {mode: 'transform', sourceUrl: url}) }
    }
    return entry
  },
  resolve(specifier, context, nextResolve) {
    if (!context.parentURL?.startsWith('file:') || !inside(fileURLToPath(context.parentURL))) {
      return nextResolve(specifier, context)
    }
    const mapped = entries.get(specifier)
    if (mapped) {
      const target = join(root, mapped)
      if (!inside(target) || !file(target)) throw new Error('没有收录此 Pascal 入口 ' + specifier)
      return link(target)
    }
    if (specifier.startsWith('.')) {
      const absolute = fileURLToPath(new URL(specifier, context.parentURL))
      if (!inside(absolute)) throw new Error('Pascal 引用超出了本地包 ' + specifier)
      const target = [absolute, absolute + '.ts', join(absolute, 'index.ts'),
        absolute + '.js', join(absolute, 'index.js')].find(file)
      if (target) return link(target)
    }
    return nextResolve(specifier, context)
  },
})
