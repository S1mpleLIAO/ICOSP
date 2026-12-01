export type JobState = 'accepted' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export interface Job {
  id: string; name: string; kind: 'prime_count' | 'slurm' | 'container'; limit: number | null; state: JobState; executor: string
  stop_requested?: boolean; template?: string | null; spec_name?: string | null; cpu: number; memory_mb: number
  created_at: string; started_at: string | null; ended_at: string | null; error: string | null
  result: Record<string,number|string|boolean> | null
}
export interface JobLog { sequence: number; stream: string; text: string; recorded_at: string }
export interface JobPage { items: Job[]; total: number; page: number; page_size: number }
export const states: Record<JobState,string> = {accepted:'排队中',running:'运行中',succeeded:'已完成',failed:'失败',cancelled:'已终止'}
export const inProgress = (state: JobState) => state === 'accepted' || state === 'running'
export const number = new Intl.NumberFormat('zh-CN',{maximumFractionDigits:6})
export interface Pool { id: string; name: string; enabled: boolean; cpu: number; memory_mb: number; used_cpu: number; used_memory_mb: number }
export interface Spec { id: string; name: string; enabled: boolean; cpu: number; memory_mb: number; pool_id: string }
export interface JobPayload { name: string; kind: 'container' | 'slurm'; spec_id: string; template?: string; limit?: number }
export function memory(mb: number) { return mb >= 1024 && mb % 1024 === 0 ? number.format(mb/1024)+' GiB' : number.format(mb)+' MiB' }
export function kindLabel(kind: Job['kind']) { return {container:'容器实例',slurm:'Slurm 作业',prime_count:'CPU 作业'}[kind] }
export function templateLabel(value: string) { return {prime_count:'素数统计',cpu_benchmark:'CPU 基准计算'}[value] || value }
export function resultLabel(value: string) {
  const labels: Record<string,string> = {limit:'计算上限',prime_count:'素数个数',largest_prime:'最大素数',cpu_seconds:'CPU 用时（秒）',iterations:'迭代次数',checksum:'校验值',sha256:'SHA-256 摘要',elapsed_seconds:'运行时间（秒）',template:'作业模板'}
  return labels[value] || value
}
export function fits(pool: Pool | undefined, spec: Spec) {
  return !!pool?.enabled && spec.enabled && pool.cpu-pool.used_cpu >= spec.cpu && pool.memory_mb-pool.used_memory_mb >= spec.memory_mb
}
