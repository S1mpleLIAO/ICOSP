export type AppKind = 'agent' | 'workflow'
export const appKindName: Record<AppKind, string> = { agent: 'Agent', workflow: '工作流' }
export interface AgentApp {
  id: string
  kind: AppKind
  name: string
  description: string
  status: 'draft'
  revision: number
  created_at: string
  updated_at: string
}
