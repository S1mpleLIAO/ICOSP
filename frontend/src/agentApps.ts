export type AppKind = 'agent' | 'workflow'
export const appKindName: Record<AppKind, string> = { agent: 'Agent', workflow: '工作流' }

export interface AgentConfig {
  model_id: string | null
  instructions: string
  tool_ids: string[]
  knowledge_base_ids: string[]
  skill_ids: string[]
  file_ids: string[]
}

export interface AgentApp extends AgentConfig {
  id: string
  kind: AppKind
  name: string
  description: string
  status: 'draft'
  revision: number
  created_at: string
  updated_at: string
}

export interface AgentMaterial {
  id: string
  name: string
  description: string
  filename: string
  scope: 'private' | 'shared'
  status: 'queued' | 'parsing' | 'ready' | 'failed'
  error?: string
}

export interface AgentTool {
  id: string
  name: string
  description: string
  group: string
}

export interface AgentModel {
  id: string
  name: string
  kind: 'llm' | 'embedding'
  scope: 'shared' | 'private'
  enabled?: boolean
}

export interface PreviewMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface ToolCall {
  tool: string
  arguments: Record<string, unknown>
  result: unknown
  ok: boolean
}

export interface PreviewResult {
  answer: string
  trace: ToolCall[]
  error?: string
}
