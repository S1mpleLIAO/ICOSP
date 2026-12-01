<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, newKey, request, type Session } from './api'
import { fits, memory, type Job, type JobPayload, type Pool, type Spec } from './computeJobs'
import Field from './Field.vue'

const props = defineProps<{ session: Session; pools: Pool[]; specs: Spec[]; kind: 'slurm'|'container' }>()
const emit = defineEmits<{ ended: [message:string]; refresh: [] }>()
const storageKey = 'icosp.compute.submission.v2.'+props.session.user_id+'.'+props.kind
type Attempt = { payload: JobPayload; key: string }
function readAttempt(): Attempt | undefined {
  try {
    const a = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
    if (a?.payload?.kind === props.kind && typeof a.key === 'string') return a
  } catch { /* Storage may be disabled. */ }
}
let attempt = readAttempt()
const name = ref(attempt?.payload.name || '')
const requested = new URLSearchParams(location.search).get('spec')
const specId = ref(requested || attempt?.payload.spec_id || '')
const template = ref(attempt?.payload.template || 'prime_count')
const limit = ref(String(attempt?.payload.limit ?? 100000))
const busy = ref(false)
const error = ref('')
const field = ref('')
const conflict = ref(false)
const selected = computed(() => props.specs.find(spec => spec.id === specId.value))
function poolFor(spec: Spec) { return props.pools.find(pool => pool.id === spec.pool_id) }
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
  if (busy.value) return
  field.value = error.value = ''
  conflict.value = false
  const label = name.value.trim()
  if (!label || [...label].length>80) return invalid('name','请输入 1 至 80 个字符的名称。')
  if (!specId.value) return invalid('spec','请选择资源规格。')
  const payload: JobPayload = {name:label,kind:props.kind,spec_id:specId.value}
  if (props.kind === 'slurm') {
    const bound = Number(limit.value)
    if (!Number.isInteger(bound) || bound<1000 || bound>5000000) return invalid('limit','请输入 1,000 至 5,000,000 范围内的整数。')
    payload.template = template.value
    payload.limit = bound
  }
  const repeated = attempt && JSON.stringify(attempt.payload) === JSON.stringify(payload)
  if (!repeated && !selected.value) return invalid('spec','当前规格不可用，请刷新资源后重新选择。')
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
      if (problem.status === 409 || problem.status === 429) emit('refresh')
    }
  } finally { busy.value = false }
}
</script>
<template>
  <section class="details-card compute-card job-form-card">
    <h2>{{ kind === 'container' ? '实例配置' : '作业配置' }}</h2>
    <p v-if="!specs.length" class="job-caption">暂无已启用的规格，请联系管理员配置资源。</p>
    <form novalidate @submit.prevent="submit" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <fieldset class="compute-fields" :disabled="busy">
        <Field v-model="name" name="job-name" :label="kind === 'container' ? '实例名称' : '作业名称'" :maxlength="80" required :error="field === 'name' ? error : ''"/>
        <div class="field"><label for="job-spec">资源规格</label>
          <select id="job-spec" v-model="specId" required :aria-invalid="field === 'spec'" :aria-describedby="field === 'spec' ? 'job-submit-error' : undefined">
            <option disabled value="">选择资源规格</option>
            <option v-for="spec in specs" :key="spec.id" :value="spec.id">{{ spec.name }} · {{ spec.cpu }} 核 / {{ memory(spec.memory_mb) }} · {{ poolFor(spec)?.name }}{{ fits(poolFor(spec),spec) ? '' : '（需排队）' }}</option>
          </select><small v-if="selected && !fits(poolFor(selected),selected)">当前资源不足，提交后将排队等待空闲资源。</small></div>
        <template v-if="kind === 'slurm'">
          <div class="field"><label for="job-template">作业模板</label><select id="job-template" v-model="template"><option value="prime_count">素数统计</option><option value="cpu_benchmark">CPU 基准计算</option></select></div>
          <div class="field"><label for="job-limit">{{ template === 'cpu_benchmark' ? '基准负载' : '计算上限' }}</label>
            <div class="input-wrap" :class="{invalid:field === 'limit'}"><input id="job-limit" v-model="limit" type="number" min="1000" max="5000000" step="1" required :aria-invalid="field === 'limit'" :aria-describedby="field === 'limit' ? 'job-submit-error' : 'job-limit-hint'"></div>
            <small id="job-limit-hint">{{ template === 'cpu_benchmark' ? '1,000 至 5,000,000，对应约 4 至 10 秒 CPU 用时。' : '1,000 至 5,000,000 的整数' }}</small></div>
        </template>
      </fieldset>
      <p v-if="error && field !== 'name'" id="job-submit-error" class="notice negative" role="alert">{{ error }}
        <button v-if="conflict" type="button" class="text-button" @click="persist(); conflict=false; error=''">使用新的提交标识</button></p>
      <ElButton type="primary" native-type="submit" :disabled="!specs.length && !attempt" :loading="busy">{{ kind === 'container' ? '开通实例' : '提交作业' }}</ElButton>
    </form>
  </section>
</template>
