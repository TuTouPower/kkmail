#!/usr/bin/env node
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const designSystemDir = resolve(root, 'src/design-system')

export function extractBreakpointValues(source) {
  const objectBody = source.match(/BREAKPOINTS\s*=\s*\{([\s\S]*?)\}/)?.[1]
  if (!objectBody) return null
  return {
    configured: new Set([...objectBody.matchAll(/[A-Za-z]+\s*:\s*(\d+)/g)].map((match) => Number(match[1]))),
    mobile: Number(objectBody.match(/mobile\s*:\s*(\d+)/)?.[1]),
  }
}

export function collectWidthValues(prelude) {
  const values = new Set()
  for (const match of prelude.matchAll(/(?:min|max)-width\s*:\s*(\d+)px/g)) values.add(Number(match[1]))
  for (const match of prelude.matchAll(/width\s*(?:<=|>=|<|>)\s*(\d+)px/g)) values.add(Number(match[1]))
  for (const match of prelude.matchAll(/(\d+)px\s*(?:<=|>=|<|>)\s*width/g)) values.add(Number(match[1]))
  return [...values]
}

export function findBreakpointViolations(files, configured, mobile) {
  const problems = []
  let mobileMediaUsed = false
  for (const [file, css] of Object.entries(files)) {
    for (const match of css.matchAll(/@(media|container)\b([^{]*)\{/g)) {
      const kind = match[1]
      const values = collectWidthValues(match[2])
      if (kind === 'media' && values.includes(mobile)) mobileMediaUsed = true
      for (const value of values) {
        if (!configured.has(value)) {
          problems.push(`${file}: @${kind} 宽度 ${value}px 不在 breakpoints.ts 的单一来源中`)
        }
      }
    }
  }
  if (!mobileMediaUsed) problems.push(`design-system CSS: 没有使用 mobile 断点 ${mobile}px 的媒体查询`)
  return problems
}

export function findToolbarContractProblems(css) {
  const problems = []
  const actionsStart = css.indexOf('.app-toolbar-actions')
  if (actionsStart < 0) {
    problems.push('components.css: 缺少共享 .app-toolbar-actions 契约')
    return problems
  }
  const block = css.slice(actionsStart, css.indexOf('}', actionsStart))
  if (/position\s*:\s*absolute/.test(block) || /translate\s*\(/.test(block)) {
    problems.push('components.css: 工具栏操作区仍使用绝对定位覆盖主信息')
  }
  if (!/\bflex\s*:\s*0\s+0\s+auto/.test(block)) {
    problems.push('components.css: 工具栏操作区缺少 flex:0 0 auto 收缩保护')
  }
  return problems
}

export function readDesignSystemCss(directory = designSystemDir) {
  const files = {}
  for (const entry of readdirSync(directory)) {
    const full = join(directory, entry)
    if (statSync(full).isFile() && entry.endsWith('.css')) {
      files[relative(directory, full)] = readFileSync(full, 'utf8')
    }
  }
  return files
}

function run() {
  const breakpointsSrc = readFileSync(resolve(root, 'src/design-system/breakpoints.ts'), 'utf8')
  const files = readDesignSystemCss()
  const problems = []
  const breakpoints = extractBreakpointValues(breakpointsSrc)
  if (!breakpoints) {
    problems.push('breakpoints.ts: 找不到 BREAKPOINTS 定义')
  } else if (!Number.isFinite(breakpoints.mobile)) {
    problems.push('breakpoints.ts: 缺少 mobile 断点')
  } else {
    problems.push(...findBreakpointViolations(files, breakpoints.configured, breakpoints.mobile))
  }
  if (!files['components.css']) {
    problems.push('design-system: 缺少 components.css')
  } else {
    problems.push(...findToolbarContractProblems(files['components.css']))
  }

  if (problems.length > 0) {
    console.error(problems.map((problem) => `FAIL: ${problem}`).join('\n'))
    process.exit(1)
  }
  console.log('布局契约与断点单一来源检查通过')
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  run()
}
