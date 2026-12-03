export type JobState = 'accepted' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type LeaseUnit = 'day' | 'month' | 'year'
export type EndReason = 'user_stop' | 'lease_expired' | 'runtime_exit' | 'start_failed' | 'replaced'
export const leaseUnits: Record<LeaseUnit,string> = {day:'天',month:'个月',year:'年'}
export const leaseMax: Record<LeaseUnit,number> = {day:30,month:12,year:3}

export interface ComputeImage { tag: string; family: string; version: string; enabled: boolean }
export interface ProductDetails { cpu_type: string; memory_type: string; scenario: string }
export interface Job {
  requested_image: string | null; product_details: ProductDetails | null
  id: string; name: string; kind: 'prime_count' | 'slurm' | 'container'; limit: number | null; state: JobState; executor: string
  stop_requested?: boolean; template?: string | null; spec_id: string; spec_name?: string | null; cpu: number; memory_mb: number
  pool_id: string; pool_name: string | null; lease_unit: LeaseUnit | null; lease_value: number | null
  expires_at: string | null; end_reason: EndReason | null; releasing: boolean; cleanup_pending: boolean; queue_ahead: number | null; queue_reason: string | null
  execution_mode: 'LOCAL_CONTAINER' | 'LOCAL_BATCH'; image: string | null; timeout_seconds: number | null; replaces_job_id: string | null
  created_at: string; started_at: string | null; ended_at: string | null; error: string | null
  result: Record<string,number|string|boolean> | null
}
export interface JobLog { sequence: number; stream: string; text: string; recorded_at: string }
export interface JobPage { items: Job[]; total: number; page: number; page_size: number }
export const states: Record<JobState,string> = {accepted:'排队中',running:'运行中',succeeded:'已完成',failed:'失败',cancelled:'已终止'}
export const inProgress = (state: JobState) => state === 'accepted' || state === 'running'
export const number = new Intl.NumberFormat('zh-CN',{maximumFractionDigits:6})
interface Capacity { cpu: number; memory_mb: number }
export interface Pool extends Capacity {
  gpu_count: number; gpu_model: string
  id: string; name: string; enabled: boolean; draining: boolean; queued_count?: number
  used_cpu: number; used_memory_mb: number
  capacity_floor?: Capacity & { running: Capacity; largest_request: Capacity; largest_spec: Capacity }
}
export interface Spec extends Capacity, ProductDetails { gpu_count: number; gpu_model: string; id: string; name: string; enabled: boolean; pool_id: string }
export type SpecSnapshot = Pick<Spec, 'cpu' | 'memory_mb' | 'name' | 'pool_id'> & Partial<ProductDetails>
export function specSnapshot(spec: Spec): SpecSnapshot {
  return {cpu:spec.cpu, memory_mb:spec.memory_mb, name:spec.name, pool_id:spec.pool_id, cpu_type:spec.cpu_type, memory_type:spec.memory_type, scenario:spec.scenario}
}
export interface JobPayload {
  requested_image?: string
  name: string; kind: 'container' | 'slurm'; spec_id: string; template?: string; limit?: number
  lease_unit?: LeaseUnit; lease_value?: number; expected_spec?: SpecSnapshot
}
export function memory(mb: number) { return mb >= 1024 && mb % 1024 === 0 ? number.format(mb/1024)+' GiB' : number.format(mb)+' MiB' }
export function kindLabel(kind: Job['kind']) { return {container:'容器实例',slurm:'本机批作业',prime_count:'CPU 作业'}[kind] }
export function templateLabel(value: string) { return {prime_count:'素数统计',cpu_benchmark:'CPU 基准计算'}[value] || value }
export function resultLabel(value: string) {
  const labels: Record<string,string> = {limit:'计算上限',prime_count:'素数个数',largest_prime:'最大素数',cpu_seconds:'CPU 用时（秒）',iterations:'迭代次数',checksum:'校验值',sha256:'SHA-256 摘要',elapsed_seconds:'运行时间（秒）',template:'作业模板'}
  return labels[value] || value
}
export function fits(pool: Pool | undefined, spec: Spec) {
  return !!pool?.enabled && !pool.draining && spec.enabled && !pool.queued_count &&
    pool.cpu-pool.used_cpu >= spec.cpu && pool.memory_mb-pool.used_memory_mb >= spec.memory_mb
}
export function leaseText(job: Job) {
  return job.lease_unit && job.lease_value ? job.lease_value+' '+leaseUnits[job.lease_unit] : '历史实例 · 未设租期'
}
const beijing = new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})
export function beijingTime(value: string | null) { return value ? beijing.format(new Date(value)) : '—' }
export function expiryNotice(job: Job, now: number) {
  if (job.kind !== 'container' || job.state !== 'running' || job.releasing || !job.expires_at) return ''
  const minutes = (Date.parse(job.expires_at) - now) / 60000
  if (minutes <= 0) return '已到期，等待回收'
  if (minutes <= 10) return '即将到期 · 剩余 '+Math.ceil(minutes)+' 分钟'
  if ((job.lease_unit === 'month' || job.lease_unit === 'year') && minutes <= 7*1440)
    return minutes <= 60 ? '即将到期 · 剩余 '+Math.ceil(minutes)+' 分钟' :
      minutes <= 1440 ? '即将到期 · 剩余 '+Math.ceil(minutes/60)+' 小时' : '即将到期 · 剩余 '+Math.ceil(minutes/1440)+' 天'
  return ''
}
export function jobStatus(job: Job) {
  if (job.releasing) return job.cleanup_pending ? '释放待确认' : '正在释放'
  if (job.kind === 'container' && job.end_reason === 'user_stop' && job.started_at && !inProgress(job.state)) return '已释放'
  if (job.end_reason === 'lease_expired') return '已到期'
  if (job.end_reason === 'replaced') return '已更换规格'
  return states[job.state]
}
