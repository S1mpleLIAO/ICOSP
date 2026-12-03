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
const search = ref('')
const filterType = ref('')
const records = computed(() => isPool.value ? props.pools : props.specs.filter(spec =>
  spec.name.toLowerCase().includes(search.value.trim().toLowerCase()) &&
  (!filterType.value || filterType.value === (spec.gpu_count ? 'GPU' : 'CPU'))))
const hardware = ref<'CPU' | 'GPU'>('CPU')
const matchingPools = computed(() => props.pools.filter(pool => !!pool.gpu_count === (hardware.value === 'GPU')))
const gpuCards = ref('')
const gpuModel = ref('')
const cpuType = ref('通用 CPU')
const memoryType = ref('系统内存')
const scenario = ref('通用计算')
function chooseHardware() {
  poolId.value = matchingPools.value[0]?.id || ''
  gpuCards.value = ''
  gpuModel.value = ''
}
function copies(row: Spec, available: boolean) {
  const pool = props.pools.find(item => item.id === row.pool_id)
  if (!pool || (available && (!row.enabled || !pool.enabled || pool.draining || row.gpu_count))) return 0
  return Math.min(Math.floor((pool.cpu - (available ? pool.used_cpu : 0)) / row.cpu),
    Math.floor((pool.memory_mb - (available ? pool.used_memory_mb : 0)) / row.memory_mb),
    row.gpu_count ? Math.floor(pool.gpu_count / row.gpu_count) : Infinity)
}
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
const actionError = ref('')
const switching = ref('')
const initialEnabled = ref(true)
const floor = computed(() => isPool.value ? props.pools.find(pool => pool.id === editing.value)?.capacity_floor : undefined)
const form = ref<HTMLFormElement>()
type Allocation = {id:string; name:string; owner_name:string; kind:Job['kind']; state:JobState; cpu:number; memory_mb:number; created_at:string; started_at:string|null; expires_at:string|null; releasing:boolean}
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
  hardware.value = item?.gpu_count ? 'GPU' : 'CPU'
  gpuCards.value = item?.gpu_count ? String(item.gpu_count) : ''
  gpuModel.value = item?.gpu_model || ''
  cpuType.value = item && 'cpu_type' in item ? item.cpu_type : '通用 CPU'
  memoryType.value = item && 'memory_type' in item ? item.memory_type : '系统内存'
  scenario.value = item && 'scenario' in item ? item.scenario : '通用计算'
  poolId.value = item && 'pool_id' in item ? item.pool_id : (matchingPools.value[0]?.id || '')
  enabled.value = item?.enabled ?? true
  initialEnabled.value = enabled.value
  error.value = field.value = notice.value = actionError.value = ''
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
  const cards = hardware.value === 'GPU' ? Number(gpuCards.value || 1) : 0
  if (hardware.value === 'GPU' && (!Number.isInteger(cards) || cards < 1 || cards > 1024))
    return invalid('gpu','GPU 卡数应为 1 至 1024 的整数。')
  if (!isPool.value && !cpuType.value.trim()) return invalid('cpu-type','请填写 CPU 类型。')
  if (!isPool.value && !memoryType.value.trim()) return invalid('memory-type','请填写内存类型。')
  if (!isPool.value && !scenario.value.trim()) return invalid('scenario','请填写所属业务场景。')
  saving.value=true
  error.value=''
  try {
    const body = {
      name: label, cpu: cores, memory_mb: mb,
      ...(!editing.value || enabled.value !== initialEnabled.value ? {enabled: enabled.value} : {}),
      gpu_count: cards,
      ...(isPool.value ? {gpu_model: hardware.value === 'GPU' ? gpuModel.value.trim() : ''} :
        {pool_id: poolId.value, cpu_type: cpuType.value.trim(), memory_type: memoryType.value.trim(), scenario: scenario.value.trim()}),
    }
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
async function changeIntake(pool: Pool) {
  if (switching.value) return
  switching.value = pool.id
  actionError.value = notice.value = ''
  try {
    const saved = await request<Pool>('/compute/pools/'+encodeURIComponent(pool.id), 'PATCH',
      {draining: !pool.draining}, props.session.access_token)
    notice.value = !saved.enabled ? '资源池已停用。' : saved.draining
      ? '已停止接收新作业。已受理作业将继续调度，全部结束后自动停用。' : '已恢复接收新作业。'
    emit('saved')
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
    else actionError.value = problem.message
    emit('saved')
  } finally { switching.value = '' }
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
    <p v-if="actionError" class="notice negative" role="alert">{{ actionError }}</p>
    <p v-if="!isPool && !pools.length" class="job-caption">请先<a href="/platforms/compute/admin/pools">新建资源池</a>，再创建规格。</p>
    <div v-if="!isPool" class="product-filters">
      <label>规格名称<input v-model="search" type="search" placeholder="搜索规格名称"></label>
      <label>规格类型<select v-model="filterType"><option value="">全部类型</option><option>CPU</option><option>GPU</option></select></label>
    </div>
    <p v-if="!records.length" class="directory-empty">暂无{{ noun }}。</p>
    <table v-else class="directory-table compute-table"><caption class="sr-only">{{ noun }}配置列表</caption>
      <thead><tr><th>名称</th><th v-if="!isPool">资源池</th><th v-if="!isPool">规格类型</th><th>CPU / 内存</th><th>GPU</th><th v-if="!isPool">场景</th><th v-if="!isPool">可用 / 总份数</th><th>状态</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in records" :key="row.id"><td data-label="名称">{{ row.name }}</td><td v-if="'pool_id' in row" data-label="资源池">{{ poolName(row.pool_id) }}</td>
        <td v-if="'pool_id' in row" data-label="规格类型">{{ row.gpu_count ? 'GPU' : 'CPU' }}</td>
        <td data-label="CPU / 内存">{{ row.cpu }} 核 / {{ memory(row.memory_mb) }}<small v-if="'cpu_type' in row" class="spec-subline">{{ row.cpu_type }} · {{ row.memory_type }}</small></td>
        <td data-label="GPU">{{ row.gpu_count ? (row.gpu_model || '通用 GPU')+' × '+row.gpu_count : '—' }}</td>
        <td v-if="'scenario' in row" data-label="业务场景">{{ row.scenario }}</td>
        <td v-if="'pool_id' in row" data-label="可用 / 总份数">{{ copies(row,true) }} / {{ copies(row,false) }}</td>
        <td data-label="状态"><span class="status-badge" :class="{off:!row.enabled}">{{ 'draining' in row && row.draining ? '已停止接收' : row.enabled ? '已启用' : '已停用' }}</span></td>
        <td data-label="操作"><div class="compute-actions"><button class="text-button" type="button" @click="edit(row)">编辑</button>
          <button v-if="'draining' in row && row.enabled" type="button" class="text-button" :disabled="!!switching"
            :title="row.draining ? '继续接收新作业' : '已受理作业继续调度，全部结束后自动停用'" @click="changeIntake(row)">{{ row.draining ? '恢复接收' : '停止接收' }}</button>
          <button v-if="'used_cpu' in row" class="text-button" type="button" @click="showAllocations(row)">查看占用</button></div></td></tr></tbody>
    </table>
  </section>
  <section v-if="selectedPool" class="details-card compute-card">
    <div class="job-heading"><h2>{{ selectedPool.name }} · 占用与排队</h2><ElButton :disabled="loadingAllocations" @click="showAllocations(selectedPool)">刷新记录</ElButton></div>
    <p v-if="allocationError" class="notice negative" role="alert">{{ allocationError }}</p>
    <p v-else-if="loadingAllocations" class="directory-empty" role="status">正在读取记录…</p>
    <p v-else-if="!allocations.length" class="directory-empty">此资源池当前没有运行或排队中的任务。</p>
    <table v-else class="directory-table compute-table"><caption class="sr-only">此资源池的运行与排队记录</caption>
      <thead><tr><th>名称</th><th>提交人</th><th>类型</th><th>状态</th><th>申请资源</th><th>申请时间</th><th>启动时间</th><th>容器到期时间</th></tr></thead>
      <tbody><tr v-for="row in allocations" :key="row.id"><td data-label="名称">{{ row.name }}</td><td data-label="提交人">{{ row.owner_name }}</td>
        <td data-label="类型">{{ kindLabel(row.kind) }}</td><td data-label="状态">{{ row.releasing ? '释放中' : states[row.state] }}</td><td data-label="申请资源">{{ row.cpu }} 核 / {{ memory(row.memory_mb) }}</td>
        <td data-label="申请时间">{{ moment(row.created_at) }}</td><td data-label="启动时间">{{ moment(row.started_at) }}</td>
        <td data-label="容器到期时间">{{ row.expires_at ? moment(row.expires_at) : row.kind === 'container' ? (row.state === 'accepted' ? '启动后计算' : '未设置到期时间') : '—' }}</td></tr></tbody>
    </table>
  </section>
  <ElDialog v-model="open" :title="(editing ? '编辑' : '新建')+noun" width="min(640px,94vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @opened="form?.querySelector('input')?.focus()">
    <form novalidate id="compute-resource-form" ref="form" @submit.prevent="save" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <fieldset class="dialog-fields product-fields" :disabled="saving">
        <Field v-model="name" name="resource-name" :label="noun+'名称 *'" :error="field === 'name' ? error : ''" required :maxlength="80"/>
        <div class="field"><label for="resource-hardware">{{ isPool ? '机器类型' : '规格类型' }} *</label>
          <select id="resource-hardware" v-model="hardware" required :disabled="!!editing" @change="chooseHardware"><option>CPU</option><option>GPU</option></select></div>
        <div v-if="!isPool" class="field"><label for="resource-pool">所属资源池 *</label><select id="resource-pool" v-model="poolId" :disabled="!!editing" :aria-invalid="field === 'pool'" :aria-describedby="field === 'pool' ? 'resource-error' : undefined" required><option disabled value="">请选择同类型资源池</option><option v-for="pool in matchingPools" :key="pool.id" :value="pool.id">{{ pool.name }}{{ pool.enabled ? '' : '（已停用）' }}</option></select></div>
        <template v-if="!isPool">
          <Field v-model="scenario" name="resource-scenario" label="所属业务场景 *" required :maxlength="80"/>
          <Field v-model="cpuType" name="resource-cpu-type" label="CPU 类型 *" required :maxlength="80"/>
          <Field v-model="memoryType" name="resource-memory-type" label="内存类型 *" required :maxlength="80"/>
        </template>
        <template v-if="hardware === 'GPU'">
          <Field v-if="isPool" v-model="gpuModel" name="resource-gpu-model" label="GPU 型号（选填）" :maxlength="80" placeholder="例如 NVIDIA A100"/>
          <div v-else class="field"><label for="resource-gpu-model">GPU 型号</label><input id="resource-gpu-model" :value="matchingPools.find(p => p.id === poolId)?.gpu_model || '通用 GPU'" readonly></div>
          <div class="field"><label for="resource-gpu">GPU 数量（张）</label><input id="resource-gpu" v-model="gpuCards" type="number" min="1" max="1024" step="1" placeholder="默认 1 张"></div>
        </template>
        <div class="field"><label for="resource-cpu">CPU 核数 *</label><div class="input-wrap"><input id="resource-cpu" v-model="cpu" type="number" :aria-invalid="field === 'cpu'" :aria-describedby="field === 'cpu' ? 'resource-error' : undefined" required min="1" max="4096" step="1"></div></div>
        <div class="field"><label for="resource-memory">内存（MiB）*</label><div class="input-wrap"><input id="resource-memory" v-model="memoryMb" type="number" :aria-invalid="field === 'memory'" :aria-describedby="field === 'memory' ? 'resource-error' : undefined" required min="32" max="16777216" step="1"></div></div>
        <div v-if="floor" class="capacity-floor">
          <strong>最低可设容量 · {{ floor.cpu }} 核 / {{ floor.memory_mb }} MiB</strong>
          <dl><div><dt>运行占用合计（含释放中）</dt><dd>{{ floor.running.cpu }} 核 / {{ floor.running.memory_mb }} MiB</dd></div>
            <div><dt>排队或运行的单项最大需求</dt><dd>{{ floor.largest_request.cpu }} 核 / {{ floor.largest_request.memory_mb }} MiB</dd></div>
            <div><dt>已启用规格的最大需求</dt><dd>{{ floor.largest_spec.cpu }} 核 / {{ floor.largest_spec.memory_mb }} MiB</dd></div></dl>
          <p>CPU 和内存分别取最大值，至少为 1 核和 32 MiB。</p>
        </div>
        <p v-if="!isPool && editing" class="job-caption">规格更新将用于后续申请。已受理作业保留申请时的名称和资源配额。</p>
        <label class="compute-check"><input id="resource-enabled" v-model="enabled" type="checkbox">启用{{ noun }}</label>
      </fieldset>
      <p v-if="error && field !== 'name'" id="resource-error" class="notice negative" role="alert">{{ error }}</p>
    </form>
    <template #footer><ElButton :disabled="saving" @click="open=false">取消</ElButton><ElButton type="primary" native-type="submit" form="compute-resource-form" :loading="saving">保存</ElButton></template>
  </ElDialog>
</template>

<style scoped>
.product-filters { display:flex; flex-wrap:wrap; gap:1rem; margin:1rem 0; }
.product-filters label { display:grid; gap:.35rem; font-size:.875rem; }
.product-filters input,.product-filters select,.product-fields .field > input { padding:.55rem; border:1px solid var(--line); border-radius:6px; }
.product-fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:1rem; }
.product-fields .capacity-floor,.product-fields .job-caption { grid-column:1/-1; }
@media(max-width:600px){ .product-fields { grid-template-columns:1fr; } }

.capacity-floor { padding: 12px; border: 1px solid var(--line); border-radius: 8px; font-size: .84rem; }
.capacity-floor dl { margin: 8px 0; display: grid; gap: 4px; }
.capacity-floor dl > div { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; }
.capacity-floor dd { margin: 0; font-variant-numeric: tabular-nums; }
.capacity-floor p { margin: 0; color: var(--muted); }
</style>
