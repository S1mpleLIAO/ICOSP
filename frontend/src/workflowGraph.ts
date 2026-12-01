export const nodeKinds = {
  input: { label: '输入', hint: '接收本次运行的输入', color: '#247d63', icon: '→' },
  template: { label: '模板', hint: '组合文字和上游变量', color: '#846535', icon: '{}' },
  tool: { label: '工具', hint: '调用可用工具', color: '#7844b2', icon: 'ƒ' },
  llm: { label: '大语言模型', hint: '发送提示词并生成回答', color: '#426bc3', icon: 'AI' },
  knowledge: { label: '知识检索', hint: '从知识库检索片段', color: '#276f8b', icon: '≡' },
  condition: { label: '条件分支', hint: '按比较结果选择路径', color: '#9a591c', icon: '⑂' },
  output: { label: '输出', hint: '返回流程结果', color: '#a24572', icon: '↗' },
} as const
export type NodeKind = keyof typeof nodeKinds
export function nodeMeta(type:string) {
  return Object.hasOwn(nodeKinds,type) ? nodeKinds[type as NodeKind] : {label:'未知类型',hint:'此节点类型不可用',color:'#677489',icon:'?'}
}
export type Branch = 'true' | 'false' | null
export interface Point { x: number; y: number }
export interface FlowNode extends Point { id: string; type: NodeKind; label: string; config: Record<string, unknown> }
export interface Edge { source: string; target: string; branch?: Branch }
export interface Note extends Point { id: string; text: string }
export interface Graph { nodes: FlowNode[]; edges: Edge[]; annotations: Note[] }
export interface SavedGraph extends Graph { revision: number }
export interface Issue { node_id: string | null; field: string; message: string }
export interface ToolParam { type?: string; description?: string; enum?: unknown[]; default?: unknown; minimum?: number; maximum?: number }
export interface FlowTool { id: string; name: string; group: string; description: string; parameters: { properties?: Record<string, ToolParam>; required?: string[] } }
export interface Catalog { tools: FlowTool[]; models: {id: string; name: string}[]; knowledge_bases: {id: string; name: string}[] }
export interface Step { node_id: string; type: NodeKind; label: string; status: 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'unknown'; started_at?:string|null; finished_at?:string|null; duration_ms?:number|null; interrupted?:boolean; input: unknown; output: unknown; error?: string | null }
export interface RunSummary { id: string; revision: number; status: 'succeeded' | 'failed' | 'running'; created_at: string; finished_at?: string | null; error?: string | null }
export interface Run extends RunSummary { inputs: Record<string, unknown>; output: unknown; steps: Step[] }
export const emptyGraph = (): Graph => ({ nodes: [], edges: [], annotations: [] })
export const edgeKey = (e: Edge) => JSON.stringify([e.source, e.target, e.branch ?? null])
export const showValue = (value: unknown) => typeof value === 'string' ? value : value === undefined ? '' : JSON.stringify(value)
export function readValue(text: string): unknown {
  try { return JSON.parse(text) } catch { return text }
}
export function makeNode(kind: NodeKind, point: Point, graph: Graph): FlowNode {
  let n = 1
  while (graph.nodes.some(node => node.id === kind + '_' + n)) n++
  const configs: Record<NodeKind, Record<string, unknown>> = {
    input: { key: 'input_' + n, required: true }, output: {}, template: { template: '' },
    condition: { left: '', operator: 'equals', right: '' }, llm: { model_id: '', prompt: '' },
    tool: { tool_id: '', arguments: {} }, knowledge: { base_id: '', query: '' },
  }
  return { id: kind + '_' + n, type: kind, label: nodeKinds[kind].label, ...point, config: configs[kind] }
}
export function upstreamNodes(graph: Graph, id: string) {
  const found = new Set<string>([id]), queue = [id]
  while (queue.length) {
    const next = queue.pop()
    for (const edge of graph.edges) {
      if (edge.target !== next || found.has(edge.source)) continue
      found.add(edge.source)
      queue.push(edge.source)
    }
  }
  return graph.nodes.filter(node => node.id !== id && found.has(node.id))
}
