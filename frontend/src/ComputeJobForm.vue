<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, newKey, request, type Session } from './api'
import { fits, inProgress, leaseMax, leaseUnits, memory, specSnapshot, type ComputeImage, type SpecSnapshot, type Job, type JobPayload, type LeaseUnit, type Pool, type Spec } from './computeJobs'
import Field from './Field.vue'

const props = defineProps<{ session: Session; images: ComputeImage[]; pools: Pool[]; specs: Spec[]; kind: 'slurm'|'container'; batchTimeoutSeconds?: number | null; containerImage?: string }>()
const emit = defineEmits<{ ended: [message:string]; refresh: [] }>()
const query = new URLSearchParams(location.search)
const from = query.get('from') || ''
const storageKey = 'icosp.compute.submission.v2.'+props.session.user_id+'.'+props.kind+(from ? '.'+from : '')
type Attempt = { payload: JobPayload; key: string }
function readAttempt(): Attempt | undefined {
  try {
    const a = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
    if (a?.payload?.kind === props.kind && typeof a.key === 'string') return a
  } catch { /* Storage may be disabled. */ }
}
let attempt = readAttempt()
const name = ref(attempt?.payload.name || '')
const specId = ref(query.get('spec') || attempt?.payload.spec_id || '')
const imageTag = ref(attempt?.payload.requested_image || (attempt ? '' : props.images[0]?.tag || ''))
const template = ref(attempt?.payload.template || 'prime_count')
const limit = ref(String(attempt?.payload.limit ?? 100000))
const leaseUnit = ref<LeaseUnit>(attempt?.payload.lease_unit || 'day')
const leaseValue = ref(String(attempt?.payload.lease_value ?? 1))
const source = ref<Job>()
const sourceError = ref('')
const confirmed = ref(false)
const rejectedSpec = ref<SpecSnapshot>()
const busy = ref(false)
const error = ref('')
const field = ref('')
const conflict = ref(false)
const quota = ref(false)
const selected = computed(() => props.specs.find(spec => spec.id === specId.value))
function poolFor(spec: Spec) { return props.pools.find(pool => pool.id === spec.pool_id) }
const pool = computed(() => selected.value && poolFor(selected.value))
const canStart = computed(() => selected.value && fits(pool.value,selected.value))
const changed = computed(() => {
  const old = source.value, spec = selected.value
  return !!old && !!spec && (spec.id !== old.spec_id || (old.spec_name && spec.name !== old.spec_name) || spec.cpu !== old.cpu || spec.memory_mb !== old.memory_mb || spec.pool_id !== old.pool_id || (old.product_details && (spec.cpu_type !== old.product_details.cpu_type || spec.memory_type !== old.product_details.memory_type || spec.scenario !== old.product_details.scenario)))
})
watch([specId, () => selected.value?.name, () => selected.value?.cpu, () => selected.value?.memory_mb, () => selected.value?.pool_id, () => selected.value?.cpu_type, () => selected.value?.memory_type, () => selected.value?.scenario], () => { confirmed.value = false })
async function loadSource() {
  if (!from) return
  sourceError.value = ''
  try {
    const old = await request<Job>('/jobs/'+encodeURIComponent(from),'GET',undefined,props.session.access_token)
    if (inProgress(old.state) || (old.kind === 'container') !== (props.kind === 'container')) {
      sourceError.value = '请从已结束的同类型运行记录重新申请。'
      return
    }
    source.value = old
    if (!attempt) {
      imageTag.value = old.requested_image ? (props.images.some(image => image.tag === old.requested_image) ? old.requested_image : '') : props.images[0]?.tag || ''
      name.value = old.name
      specId.value = props.specs.some(spec => spec.id === old.spec_id) ? old.spec_id : ''
      leaseUnit.value = old.lease_unit || 'day'
      leaseValue.value = String(old.lease_value || 1)
      template.value = old.kind === 'container' ? 'container' : old.template || 'prime_count'
      limit.value = String(old.limit ?? 100000)
    }
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else sourceError.value = problem.message
  }
}
onMounted(loadSource)
function persist(value?: Attempt) {
  attempt=value
  try {
    if (value) sessionStorage.setItem(storageKey,JSON.stringify(value))
    else sessionStorage.removeItem(storageKey)
  } catch { /* The key remains in memory. */ }
}
function invalid(key: string, message: string) {
  error.value = message
  field.value = key
  nextTick(() => document.getElementById('job-'+key)?.focus())
}
async function submit() {
  if (busy.value || (from && !source.value)) return
  field.value = error.value = ''
  conflict.value = quota.value = false
  const label = name.value.trim()
  if (!label || [...label].length>80) return invalid('name','请输入 1 至 80 个字符的名称。')
  if (!specId.value) return invalid('spec','请选择资源规格。')
  const payload: JobPayload = {name:label,kind:props.kind,spec_id:specId.value}
  if (props.kind === 'container') {
    if (!imageTag.value && !(attempt && !attempt.payload.requested_image)) return invalid('image','请选择可用的系统镜像。')
    if (imageTag.value) payload.requested_image = imageTag.value
    const count = Number(leaseValue.value)
    if (!Number.isInteger(count) || count<1 || count>leaseMax[leaseUnit.value])
      return invalid('lease','请输入 1 至 '+leaseMax[leaseUnit.value]+' 的整数。')
    payload.lease_unit = leaseUnit.value
    payload.lease_value = count
  } else {
    const bound = Number(limit.value)
    if (!Number.isInteger(bound) || bound<1000 || bound>5000000) return invalid('limit','请输入 1,000 至 5,000,000 范围内的整数。')
    payload.template = template.value
    payload.limit = bound
  }
  // Retry an uncertain submission with its original key, including pre-lease drafts.
  const prior = attempt?.payload
  const repeated = prior && prior.name === payload.name && prior.spec_id === payload.spec_id &&
    prior.requested_image === payload.requested_image && prior.template === payload.template && prior.limit === payload.limit &&
    (prior.lease_unit || 'day') === (payload.lease_unit || 'day') && (prior.lease_value ?? 1) === (payload.lease_value ?? 1)
  if (props.kind === 'container' && !repeated && !props.images.some(image => image.tag === imageTag.value))
    return invalid('image','当前镜像不可用，请重新选择。')
  if (!selected.value && !repeated) return invalid('spec','当前规格已停售，请选择其他规格。')
  if ((changed.value || rejectedSpec.value) && !confirmed.value) return invalid('confirm','请确认本次申请使用的新规格。')
  payload.expected_spec = repeated ? prior?.expected_spec : selected.value ? specSnapshot(selected.value) : undefined
  const key = repeated && attempt ? attempt.key : newKey()
  persist({payload,key})
  busy.value = true
  try {
    const job = await request<Job>('/jobs','POST',payload,props.session.access_token,{'Idempotency-Key':key})
    persist()
    location.assign('/platforms/compute/jobs?job='+encodeURIComponent(job.id))
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else {
      error.value = problem.message
      conflict.value = problem.code === 'IDEMPOTENCY_CONFLICT'
      quota.value = problem.code === 'QUOTA_EXCEEDED'
      if (problem.code === 'IMAGE_UNAVAILABLE') { persist(); imageTag.value = '' }
      if (problem.code === 'SPEC_CHANGED') {
        rejectedSpec.value = payload.expected_spec
        confirmed.value = false
        persist()
      }
      if (problem.status === 409 || problem.status === 429) emit('refresh')
    }
  } finally { busy.value = false }
}
</script>
<template>
  <section class="details-card compute-card job-form-card">
    <h2>{{ from ? (kind === 'container' ? '重新开通实例' : '重新提交作业') : (kind === 'container' ? '实例配置' : '作业配置') }}</h2>
    <p v-if="sourceError" class="notice negative" role="alert">{{ sourceError }} <button type="button" class="text-button" @click="loadSource">重新读取</button></p>
    <p v-else-if="from && !source" role="status" class="job-caption">正在读取原运行配置…</p>
    <p v-if="source" class="job-caption">原规格 {{ source.spec_name || '历史默认规格' }} · {{ source.cpu }} 核 / {{ memory(source.memory_mb) }}{{ source.pool_name ? ' · '+source.pool_name : '' }}。{{ specs.some(s => s.id === source?.spec_id) ? '确认配置后提交新的申请。' : '原规格已停售或资源池已停止接单，请选择其他规格。' }}</p>
    <p v-if="!specs.length" class="job-caption">暂无接单中的资源规格，请联系管理员。</p>
    <form novalidate @submit.prevent="submit" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <fieldset class="compute-fields" :disabled="busy || (!!from && !source)">
        <Field v-model="name" name="job-name" :label="kind === 'container' ? '实例名称' : '作业名称'" :maxlength="80" required :error="field === 'name' ? error : ''"/>
        <div class="field"><label for="job-spec">资源规格</label>
          <select id="job-spec" v-model="specId" required :aria-invalid="field === 'spec'" :aria-describedby="field === 'spec' ? 'job-submit-error' : undefined">
            <option disabled value="">选择资源规格</option>
            <option v-for="spec in specs" :key="spec.id" :value="spec.id">{{ spec.name }} · {{ spec.cpu }} 核 / {{ memory(spec.memory_mb) }} · {{ poolFor(spec)?.name }}{{ fits(poolFor(spec),spec) ? '' : '（需排队）' }}</option>
          </select></div>
        <template v-if="kind === 'container'">
          <div class="field"><label for="job-image">系统镜像</label>
            <select id="job-image" v-model="imageTag" required><option value="" disabled>请选择系统镜像</option>
              <option v-for="image in images" :key="image.tag" :value="image.tag">{{ image.family }} {{ image.version }}</option>
            </select><small>{{ images.length ? '申请将记录所选版本，本机演示环境使用 BusyBox 运行。' : '暂无启用的镜像，请联系管理员。' }}</small></div>
          <div class="field"><label for="job-unit">租期单位</label><select id="job-unit" v-model="leaseUnit"><option v-for="(text,unit) in leaseUnits" :key="unit" :value="unit">{{ text }}</option></select></div>
          <div class="field"><label for="job-lease">使用期限</label><div class="input-wrap"><input id="job-lease" v-model="leaseValue" type="number" min="1" :max="leaseMax[leaseUnit]" step="1" required :aria-invalid="field === 'lease'" :aria-describedby="field === 'lease' ? 'job-submit-error' : 'job-lease-hint'"></div>
            <small id="job-lease-hint">1 至 {{ leaseMax[leaseUnit] }} {{ leaseUnits[leaseUnit] }}，从实例实际启动时起算。</small></div>
        </template>
        <template v-else>
          <div class="field"><label for="job-template">作业模板</label><select id="job-template" v-model="template"><option value="prime_count">素数统计</option><option value="cpu_benchmark">CPU 基准计算</option></select></div>
          <div class="field"><label for="job-limit">{{ template === 'cpu_benchmark' ? '基准负载' : '计算上限' }}</label>
            <div class="input-wrap" :class="{invalid:field === 'limit'}"><input id="job-limit" v-model="limit" type="number" min="1000" max="5000000" step="1" required :aria-invalid="field === 'limit'" :aria-describedby="field === 'limit' ? 'job-submit-error' : 'job-limit-hint'"></div>
            <small id="job-limit-hint">1,000 至 5,000,000 的整数</small></div>
        </template>
      </fieldset>
      <section class="job-output" aria-label="申请摘要">
        <h3>申请摘要</h3>
        <dl class="job-metadata">
          <div><dt>资源池</dt><dd>{{ pool?.name || '待选择' }}</dd></div>
          <div><dt>申请资源</dt><dd>{{ selected ? selected.cpu+' 核 / '+memory(selected.memory_mb) : '待选择' }}</dd></div>
          <div><dt>当前可用</dt><dd>{{ pool ? (pool.cpu-pool.used_cpu)+' 核 / '+memory(pool.memory_mb-pool.used_memory_mb) : '待选择' }}</dd></div>
          <template v-if="kind === 'container'">
            <div><dt>申请镜像</dt><dd>{{ imageTag || '待选择' }}</dd></div>
            <div><dt>实际运行镜像</dt><dd>{{ containerImage || 'icosp-local-busybox:1' }}</dd></div>
            <div><dt>租期</dt><dd>{{ leaseValue || '—' }} {{ leaseUnits[leaseUnit] }}</dd></div>
            <div><dt>实例终端</dt><dd><ElButton size="small" disabled>打开终端（暂未接入）</ElButton></dd></div>
          </template>
          <template v-else>
            <div><dt>执行方式</dt><dd>本机 CPU 批处理</dd></div>
            <div><dt>执行时限</dt><dd>{{ batchTimeoutSeconds != null ? batchTimeoutSeconds+' 秒' : '以本机执行器配置为准' }}</dd></div>
            <div><dt>批处理脚本</dt><dd>提交后可下载 .sbatch</dd></div>
          </template>
        </dl>
        <p v-if="selected" class="job-caption">{{ canStart ? '当前可申请，实际启动时间以调度结果为准。' : pool?.queued_count ? '资源池已有等待任务，本次申请将按提交顺序排队。' : '可用资源不足，提交后将等待所选规格。' }}</p>
      </section>
      <p v-if="rejectedSpec" class="job-caption">提交时的规格「{{ rejectedSpec.name }}」为 {{ rejectedSpec.cpu }} 核 / {{ memory(rejectedSpec.memory_mb) }}。请核对上方当前配置后确认。</p>
      <label v-if="selected && (changed || rejectedSpec)" class="compute-check"><input id="job-confirm" v-model="confirmed" type="checkbox" :disabled="busy">确认使用当前规格「{{ selected.name }}」申请</label>
      <p v-if="error && field !== 'name'" id="job-submit-error" class="notice negative" role="alert">{{ error }}
        <a v-if="quota" class="table-link" href="/platforms/compute/jobs">查看我的运行</a>
        <button v-if="conflict" type="button" class="text-button" @click="persist(); conflict=false; error=''">使用新的提交标识</button></p>
      <ElButton type="primary" native-type="submit" :disabled="(!specs.length && !attempt) || (!!from && !source)" :loading="busy">{{ selected && !canStart ? '加入队列' : '提交申请' }}</ElButton>
    </form>
  </section>
</template>
