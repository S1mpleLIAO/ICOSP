import { edgeKey, nodeKinds, type Edge, type FlowNode, type Graph, type Note, type Point } from './workflowGraph'

const fileFormat = 'icosp.workflow'
const clipFormat = 'icosp.workflow.item'
const version = 1
export const maxFileBytes = 512000
const graphBytes = 256000
const idPattern = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/
const configKeys = {
  input: ['key', 'required', 'default'], template: ['template'], output: ['value'],
  condition: ['left', 'operator', 'right'], tool: ['tool_id', 'arguments'],
  llm: ['model_id', 'prompt'], knowledge: ['base_id', 'query'],
}
export type CanvasItem = {kind:'node'; value:FlowNode} | {kind:'note'; value:Note}
type Fields = Record<string,unknown>

function check(test:unknown, message:string): asserts test {
  if (!test) throw new Error(message)
}
function record(value:unknown): value is Fields {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}
function fields(value:unknown, allowed:string[]): asserts value is Fields {
  check(record(value) && Object.keys(value).every(key => allowed.includes(key)), '文件包含不支持的字段或对象格式。')
}
function validateValues(value:unknown, depth = 0) {
  check(depth <= 64, 'JSON 嵌套层级超过 64。')
  if (typeof value === 'number') check(Number.isFinite(value), 'JSON 数值超出范围。')
  if (typeof value === 'string') check(!value.includes('\u0000'), '文件含有无效字符。')
  if (value === null || typeof value !== 'object') return
  for (const [key, child] of Object.entries(value)) {
    const sensitive = /^(?:password|passwd|api[_-]?key|authorization|proxy-authorization|access[_-]?token|refresh[_-]?token|client[_-]?secret|private[_-]?key|secret[_-]?key)$/i
    check(!sensitive.test(key), '画布含凭据字段，请移除字段或改用集成中保存的凭据。')
    check(!['__proto__','prototype','constructor'].includes(key) && !key.includes('\u0000'), '文件含有无效字段名。')
    validateValues(child, depth + 1)
  }
}
function positioned(value:Fields): asserts value is Fields & Point & {id:string} {
  check(typeof value.id === 'string' && idPattern.test(value.id), '节点或注释的标识无效。')
  for (const v of [value.x,value.y]) check(typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 100000, '画布坐标超出范围。')
}
function node(value:unknown): FlowNode {
  fields(value,['id','type','label','x','y','config'])
  positioned(value)
  check(typeof value.type === 'string' && Object.hasOwn(nodeKinds,value.type), '节点类型不受支持。')
  check(typeof value.label === 'string' && [...value.label].length <= 100, '节点名称超出限制或格式无效。')
  const type = value.type as FlowNode['type']
  fields(value.config,configKeys[type])
  const c = value.config
  for (const k of ['key','template','tool_id','model_id','base_id','query','prompt','operator']) {
    check(!(k in c) || typeof c[k] === 'string','节点配置字段格式无效。')
  }
  check(!('arguments' in c) || record(c.arguments), '工具参数必须为 JSON 对象。')
  check(!('required' in c) || typeof c.required === 'boolean', '输入必填设置格式无效。')
  return {id:value.id, x:value.x, y:value.y, type, label:value.label, config:c}
}
function note(value:unknown): Note {
  fields(value,['id','text','x','y'])
  positioned(value)
  check(typeof value.text === 'string' && [...value.text].length <= 4000, '注释内容超出限制或格式无效。')
  return {id:value.id,x:value.x,y:value.y,text:value.text}
}
function validateGraph(value:unknown): Graph {
  fields(value,['nodes','edges','annotations'])
  check(Array.isArray(value.nodes) && value.nodes.length <= 64, '画布需要节点数组，最多 64 个节点。')
  check(Array.isArray(value.edges) && value.edges.length <= 256, '画布需要连线数组，最多 256 条连线。')
  check(Array.isArray(value.annotations) && value.annotations.length <= 64, '画布需要注释数组，最多 64 条注释。')
  validateValues(value)
  const nodes = value.nodes.map(node), annotations = value.annotations.map(note)
  const ids = new Set(nodes.map(n=>n.id))
  check(ids.size === nodes.length && new Set(annotations.map(a=>a.id)).size === annotations.length, '节点或注释的标识重复。')
  const edges = value.edges.map((edge):Edge => {
    fields(edge,['source','target','branch'])
    check(typeof edge.source === 'string' && typeof edge.target === 'string' && ids.has(edge.source) && ids.has(edge.target), '连线的端点必须存在于画布。')
    check(edge.branch == null || edge.branch === 'true' || edge.branch === 'false', '条件分支的连线格式无效。')
    return {source:edge.source, target:edge.target, branch:edge.branch ?? null}
  })
  check(new Set(edges.map(edgeKey)).size === edges.length, '画布包含重复连线。')
  const graph = {nodes,edges,annotations}
  check(new Blob([JSON.stringify(graph)]).size <= graphBytes, '画布数据超过 256 KB。')
  return graph
}
function unpack(raw:string,format:string,field:string):unknown {
  check(raw.length <= maxFileBytes,'文件过大。')
  let file:unknown
  try { file = JSON.parse(raw) } catch { throw new Error('无法解析 JSON 文件。') }
  check(record(file) && file.format === format && file.version === version,'仅支持 ICOSP 当前版本的工作流格式。')
  fields(file,['format','version',field])
  return file[field]
}
export function importWorkflow(text:string) {
  return validateGraph(unpack(text,fileFormat,'graph'))
}
export function exportWorkflow(graph:Graph) {
  return JSON.stringify({format:fileFormat,version,graph:validateGraph(graph)})
}
export function encodeCanvasItem(item:CanvasItem) {
  validateValues(item)
  return JSON.stringify({format:clipFormat,version,item})
}
export function decodeCanvasItem(raw:string): CanvasItem {
  const item = unpack(raw,clipFormat,'item')
  fields(item,['kind','value'])
  validateValues(item)
  if (item.kind === 'node') return {kind:'node',value:node(item.value)}
  check(item.kind === 'note','剪贴板内容不是节点或注释。')
  return {kind:'note',value:note(item.value)}
}
