import { request } from './api'
import { knowledgeHome } from './navigation'

export const basesPath = '/knowledge-bases'
export const basePath = (id: string) => basesPath + '/' + encodeURIComponent(id)
export const detailUrl = (id: string) => '/' + knowledgeHome + '/' + encodeURIComponent(id)
export const modeNames = { vector: '向量检索', fulltext: '全文检索', hybrid: '混合检索' } as const
export const stateNames = { queued: '等待构建', indexing: '构建中', ready: '可用', failed: '构建失败' } as const
export type RetrievalMode = keyof typeof modeNames
type BuildState = keyof typeof stateNames
export interface RetrievalSettings {
  mode: RetrievalMode
  top_k: number
  score_threshold: number | null
  semantic_weight: number
}
export interface ChunkSettings {
  chunk_size: number
  chunk_overlap: number
  separator: string
  normalize_whitespace: boolean
  remove_urls_emails: boolean
}
export function displaySeparator(value: string) {
  return value.replace(/\\/g,'\\\\').replace(/\n/g,'\\n').replace(/\t/g,'\\t').replace(/\r/g,'\\r')
}
export function parseSeparator(value: string) {
  const escapes: Record<string,string> = { n:'\n', t:'\t', r:'\r', '\\':'\\' }
  return value.replace(/\\([ntr\\])/g, (_, code: string) => escapes[code])
}
export interface KnowledgeBase extends RetrievalSettings, ChunkSettings {
  id: string
  name: string
  description: string
  model_id: string | null
  pending_mode: RetrievalMode | null
  pending_model_id: string | null
  document_count: number
  chunk_count: number
  status: BuildState
  error: string
  updated_at: string
}
export interface KnowledgeDocument extends ChunkSettings {
  processed_chunks: number
  total_chunks: number | null
  id: string
  filename: string
  status: BuildState
  enabled: boolean
  error: string
  chunk_count: number
}
export interface BaseDetail extends KnowledgeBase { documents: KnowledgeDocument[] }
export interface Fragment { position: number; text: string; chapter: string | null; page: number | null }
export interface SearchResult extends Fragment { generation: string; document_id: string; filename: string; score: number }
export interface Upload { id: string; filename: string; status: 'queued'|'parsing'|'ready'|'failed'; error?: string }
export interface Preview { chunks: Fragment[]; chunk_count: number }
export interface EmbeddingModel { id: string; name: string; kind: string; scope: string; enabled?: boolean }
export const defaultRetrieval = (): RetrievalSettings => ({ mode: 'hybrid', top_k: 5, score_threshold: null, semantic_weight: .7 })
export function retrievalFrom(base: KnowledgeBase): RetrievalSettings {
  return {mode:base.mode, top_k:base.top_k, score_threshold:base.score_threshold, semantic_weight:base.semantic_weight}
}
export async function embeddingModels(token: string) {
  const data = await request<{items: EmbeddingModel[]}>('/models','GET',undefined,token)
  return data.items.filter(item => item.kind === 'embedding' && item.enabled !== false)
}
export function describeFragment(f: Fragment) {
  return [f.chapter, f.page == null ? '' : '第 '+f.page+' 页', '分段 '+f.position].filter(Boolean).join(' · ')
}
export const building = (state: BuildState) => state === 'indexing' || state === 'queued'
