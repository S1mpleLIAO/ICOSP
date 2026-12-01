<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request, type Session } from './api'
import { moment } from './dateFormat'
import { kindLabel, memory, states, type Job, type JobState, type Pool, type Spec } from './computeJobs'
import Field from './Field.vue'

const props = defineProps<{ mode: 'pools'|'specs'; pools: Pool[]; specs: Spec[]; session: Session }>()
const emit = defineEmits<{ saved: []; ended: [message:string] }>()
const isPool = computed(() => props.mode === 'pools')
const noun = computed(() => isPool.value ? '资源池' : '规格')
const records = computed(() => isPool.value ? props.pools : props.specs)
const open = ref(false)
const editing = ref('')
const name = ref('')
const cpu = ref('1')
const memoryMb = ref('256')
const poolId = ref('')
const enabled = ref(true)
const saving = ref(false)
const error = ref('')
const field = ref('')
const notice = ref('')
const form = ref<HTMLFormElement>()
type Allocation = {id:string; name:string; owner_name:string; kind:Job['kind']; state:JobState; cpu:number; memory_mb:number; created_at:string; started_at:string|null}
const selectedPool = ref<Pool>()
const allocations = ref<Allocation[]>([])
const loadingAllocations = ref(false)
const allocationError = ref('')
let generation = 0
function poolName(id: string) { return props.pools.find(pool => pool.id === id)?.name || id }
function edit(item?: Pool|Spec) {
  editing.value = item?.id || ''
  name.value = item?.name || ''
  cpu.value = String(item?.cpu ?? 1)
  memoryMb.value = String(item?.memory_mb ?? 256)
  poolId.value = item && 'pool_id' in item ? item.pool_id : (props.pools[0]?.id || '')
  enabled.value = item?.enabled ?? true
  error.value = field.value = notice.value = ''
  open.value = true
}
function invalid(id: string, message: string) {
  field.value = id
  error.value = message
  document.getElementById('resource-'+id)?.focus()
}
async function save() {
  if (saving.value) return
  field.value=''
  const label = name.value.trim()
  if (!label || [...label].length > 80) return invalid('name','请输入 1 至 80 个字符的名称。')
  if (!isPool.value && !poolId.value) return invalid('pool','请选择所属资源池。')
  const cores=Number(cpu.value), mb=Number(memoryMb.value)
  if (!Number.isInteger(cores) || cores<1 || cores>4096) return invalid('cpu','CPU 核数应为 1 至 4,096 的整数。')
  if (!Number.isInteger(mb) || mb<32 || mb>16777216) return invalid('memory','内存应为 32 至 16,777,216 MiB 的整数。')
  saving.value=true
  error.value=''
  try {
    const body = {name:label,cpu:cores,memory_mb:mb,enabled:enabled.value,...(isPool.value ? {} : {pool_id:poolId.value})}
    const suffix = editing.value ? '/'+encodeURIComponent(editing.value) : ''
    await request('/compute/'+props.mode+suffix,editing.value ? 'PATCH' : 'POST',body,props.session.access_token)
    notice.value = noun.value+'「'+label+'」已保存。'
    open.value=false
    emit('saved')
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value=problem.message
  } finally { saving.value=false }
}
async function showAllocations(pool: Pool) {
  const current = ++generation
  selectedPool.value=pool
  allocations.value=[]
  allocationError.value=''
  loadingAllocations.value=true
  try {
    const result = await request<{items:Allocation[]}>('/compute/pools/'+encodeURIComponent(pool.id)+'/allocations','GET',undefined,props.session.access_token)
    if (current === generation) allocations.value=result.items
  } catch (e) {
    if (current !== generation) return
    const problem=e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else allocationError.value=problem.message
  } finally { if (current === generation) loadingAllocations.value=false }
}
</script>
<template>
  <section class="details-card compute-card">
    <div class="job-heading"><h2>{{ noun }}列表</h2><ElButton type="primary" :disabled="!isPool && !pools.length" @click="edit()">新建{{ noun }}</ElButton></div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="!isPool && !pools.length" class="job-caption">请先<a href="/platforms/compute/admin/pools">新建资源池</a>，再创建规格。</p>
    <p v-if="!records.length" class="directory-empty">暂无{{ noun }}。</p>
    <table v-else class="directory-table compute-table"><caption class="sr-only">{{ noun }}配置列表</caption>
      <thead><tr><th>名称</th><th v-if="!isPool">资源池</th><th>CPU</th><th>内存</th><th>状态</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in records" :key="row.id"><td data-label="名称">{{ row.name }}</td><td v-if="'pool_id' in row" data-label="资源池">{{ poolName(row.pool_id) }}</td>
        <td data-label="CPU">{{ row.cpu }} 核</td><td data-label="内存">{{ memory(row.memory_mb) }}</td>
        <td data-label="状态"><span class="status-badge" :class="{off:!row.enabled}">{{ row.enabled ? '已启用' : '已停用' }}</span></td>
        <td data-label="操作"><div class="compute-actions"><button class="text-button" type="button" @click="edit(row)">编辑</button>
          <button v-if="'used_cpu' in row" class="text-button" type="button" @click="showAllocations(row)">查看占用</button></div></td></tr></tbody>
    </table>
  </section>
  <section v-if="selectedPool" class="details-card compute-card">
    <div class="job-heading"><h2>{{ selectedPool.name }} · 占用与排队</h2><ElButton :disabled="loadingAllocations" @click="showAllocations(selectedPool)">刷新记录</ElButton></div>
    <p v-if="allocationError" class="notice negative" role="alert">{{ allocationError }}</p>
    <p v-else-if="loadingAllocations" class="directory-empty" role="status">正在读取记录…</p>
    <p v-else-if="!allocations.length" class="directory-empty">此资源池当前没有运行或排队中的任务。</p>
    <table v-else class="directory-table compute-table"><caption class="sr-only">此资源池的运行与排队记录</caption>
      <thead><tr><th>名称</th><th>提交人</th><th>类型</th><th>状态</th><th>申请资源</th><th>提交时间</th></tr></thead>
      <tbody><tr v-for="row in allocations" :key="row.id"><td data-label="名称">{{ row.name }}</td><td data-label="提交人">{{ row.owner_name }}</td>
        <td data-label="类型">{{ kindLabel(row.kind) }}</td><td data-label="状态">{{ states[row.state] }}</td><td data-label="申请资源">{{ row.cpu }} 核 / {{ memory(row.memory_mb) }}</td>
        <td data-label="提交时间">{{ moment(row.created_at) }}</td></tr></tbody>
    </table>
  </section>
  <ElDialog v-model="open" :title="(editing ? '编辑' : '新建')+noun" width="min(480px,92vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @opened="form?.querySelector('input')?.focus()">
    <form novalidate id="compute-resource-form" ref="form" @submit.prevent="save" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <fieldset class="dialog-fields" :disabled="saving">
        <Field v-model="name" name="resource-name" :label="noun+'名称'" :error="field === 'name' ? error : ''" required :maxlength="80"/>
        <div v-if="!isPool" class="field"><label for="resource-pool">所属资源池</label><select id="resource-pool" v-model="poolId" :disabled="!!editing" :aria-invalid="field === 'pool'" :aria-describedby="field === 'pool' ? 'resource-error' : undefined" required><option v-for="pool in pools" :key="pool.id" :value="pool.id">{{ pool.name }}{{ pool.enabled ? '' : '（已停用）' }}</option></select></div>
        <div class="field"><label for="resource-cpu">CPU 核数</label><div class="input-wrap"><input id="resource-cpu" v-model="cpu" type="number" :aria-invalid="field === 'cpu'" :aria-describedby="field === 'cpu' ? 'resource-error' : undefined" required min="1" max="4096" step="1"></div></div>
        <div class="field"><label for="resource-memory">内存（MiB）</label><div class="input-wrap"><input id="resource-memory" v-model="memoryMb" type="number" :aria-invalid="field === 'memory'" :aria-describedby="field === 'memory' ? 'resource-error' : undefined" required min="32" max="16777216" step="1"></div></div>
        <label class="compute-check"><input id="resource-enabled" v-model="enabled" type="checkbox">启用{{ noun }}</label>
      </fieldset>
      <p v-if="error && field !== 'name'" id="resource-error" class="notice negative" role="alert">{{ error }}</p>
    </form>
    <template #footer><ElButton :disabled="saving" @click="open=false">取消</ElButton><ElButton type="primary" native-type="submit" form="compute-resource-form" :loading="saving">保存</ElButton></template>
  </ElDialog>
</template>
