<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, newKey, request, type Session } from './api'
import { beijingTime, expiryNotice, fits, inProgress, jobStatus, kindLabel, leaseText, memory, number, resultLabel, specSnapshot, templateLabel, type SpecSnapshot, type EndReason, type Job, type JobLog, type JobPage, type Pool, type Spec } from './computeJobs'

const props = defineProps<{session: Session; specs: Spec[]; pools: Pool[]}>()
const emit = defineEmits<{ended:[message:string]; refresh:[]}>()
const pageSize = 20
const page = ref(1)
const selected = ref('')
const rows = ref<Job[]>([])
const total = ref(0)
const pages = computed(() => Math.max(1,Math.ceil(total.value/pageSize)))
const detail = ref<Job>()
const logs = ref<JobLog[]>([])
const ready = ref(false)
const busy = ref(false)
const listError = ref('')
const detailError = ref('')
const logError = ref('')
const stopTarget = ref<Job>()
const stopping = ref(false)
const stopError = ref('')

const now = ref(Date.now())
const actionMessage = ref('')
const changing = ref(false)
const replaceOpen = ref(false)
const replacementSpec = ref('')
const replaceError = ref('')
type ReplacementAttempt = {job: string; spec: string; key: string; expected_spec?: SpecSnapshot}
const pending = ref<ReplacementAttempt>()
const previousSpec = ref<SpecSnapshot>()
const confirmedSnapshot = ref('')
const replaceStorage = 'icosp.compute.replace.'+props.session.user_id+'.'
function persistReplace(id: string, value?: ReplacementAttempt) {
  pending.value = value
  try {
    if (value) sessionStorage.setItem(replaceStorage+id,JSON.stringify(value))
    else sessionStorage.removeItem(replaceStorage+id)
  } catch { /* Keep the pending key in memory. */ }
}
function readReplace(id: string) {
  try {
    const value = JSON.parse(sessionStorage.getItem(replaceStorage+id) || 'null')
    return value?.job === id && typeof value.spec === 'string' && typeof value.key === 'string' ? value : undefined
  } catch { return undefined }
}
const alternatives = computed(() => props.specs.filter(spec => spec.id !== detail.value?.spec_id))
const replacement = computed(() => alternatives.value.find(spec => spec.id === replacementSpec.value))
const displayedSnapshot = computed(() => replacement.value ? JSON.stringify([replacement.value.id,specSnapshot(replacement.value)]) : '')
function poolFor(spec: Spec) { return props.pools.find(pool => pool.id === spec.pool_id) }
function openReplace() {
  replacementSpec.value = pending.value?.spec || ''
  previousSpec.value = undefined
  confirmedSnapshot.value = ''
  replaceError.value = ''
  replaceOpen.value = true
  emit('refresh')
}
async function replaceQueued() {
  const original = detail.value
  if (!original || changing.value || !replacementSpec.value) return
  const spec = replacementSpec.value
  const retry = pending.value?.job === original.id && pending.value.spec === spec ? pending.value : undefined
  if (!retry && (!replacement.value || (previousSpec.value && confirmedSnapshot.value !== displayedSnapshot.value))) return
  const attempt = retry || {job:original.id,spec,key:newKey(),expected_spec:replacement.value && specSnapshot(replacement.value)}
  persistReplace(original.id,attempt)
  changing.value = true
  replaceError.value = ''
  try {
    const next = await request<Job>('/jobs/'+encodeURIComponent(original.id)+'/replace','POST',{spec_id:spec,expected_spec:attempt.expected_spec},props.session.access_token,{'Idempotency-Key':attempt.key})
    persistReplace(original.id)
    replaceOpen.value = false
    change(1,next.id)
    focusDetail()
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else {
      // On an unknown outcome, retry the same request to recover the new job.
      if (problem.status >= 400 && problem.status < 500) persistReplace(original.id)
      replaceError.value = problem.message
      if (problem.code === 'SPEC_CHANGED') {
        previousSpec.value = attempt.expected_spec
        confirmedSnapshot.value = ''
      }
      if (problem.code === 'JOB_NOT_QUEUED') {
        actionMessage.value = problem.message
        replaceOpen.value = false
      }
      emit('refresh')
      await refresh()
    }
  } finally { changing.value = false }
}
const reasons: Record<EndReason,string> = {user_stop:'用户主动结束',lease_expired:'租期届满',runtime_exit:'运行进程退出',start_failed:'启动失败',replaced:'原排队申请已更换规格'}
function reopenUrl(job: Job) {
  return '/platforms/compute/'+(job.kind === 'container' ? 'containers' : 'slurm')+'/new?from='+encodeURIComponent(job.id)
}
function stopLabel(job: Job) {
  return job.state === 'accepted' ? '取消排队' : job.kind === 'container' ? '释放实例' : '取消作业'
}
const exporting = ref(false)
const exportError = ref('')
async function downloadScript() {
  if (!detail.value || exporting.value) return
  const id = detail.value.id
  exporting.value = true
  exportError.value = ''
  try {
    const file = await request<{filename:string; content:string}>('/jobs/'+encodeURIComponent(id)+'/batch-script','GET',undefined,props.session.access_token)
    const link = document.createElement('a')
    const url = URL.createObjectURL(new Blob([file.content], {type:'text/plain;charset=utf-8'}))
    link.href = url
    link.download = file.filename
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url),1000)
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else if (selected.value === id) exportError.value = problem.message
  } finally { exporting.value = false }
}
const detailHeading = ref<HTMLElement>()
let version = 0
let timer: ReturnType<typeof setTimeout> | undefined
let active = true
function url(n: number, id = '') {
  const query = new URLSearchParams()
  if (n > 1) query.set('page',String(n))
  if (id) query.set('job',id)
  return '/platforms/compute/jobs'+(query.size ? '?' + query : '')
}
function change(n: number, id: string, replace = false) {
  if (id !== selected.value) {
    exportError.value=actionMessage.value=''
    detail.value=undefined
    logs.value=[]
    detailError.value=logError.value=''
    replaceOpen.value=false
    pending.value=readReplace(id)
  }
  if (n !== page.value) { ready.value=false; rows.value=[] }
  page.value=n
  selected.value=id
  const target = url(n,id)
  if (location.pathname+location.search !== target) {
    if (replace) history.replaceState(null,'',target)
    else history.pushState(null,'',target)
  }
  refresh()
}
function fromUrl() {
  if (location.pathname !== '/platforms/compute/jobs') return
  const query = new URLSearchParams(location.search)
  const n = Number(query.get('page') || 1)
  const id = query.get('job') || ''
  change(Number.isSafeInteger(n) && n > 0 && n <= 2147483647 ? n : 1, /^[A-Za-z0-9_-]{1,128}$/.test(id) ? id : '',true)
}
function focusDetail() {
  nextTick(() => detailHeading.value?.focus())
}
function follow(event: MouseEvent, n: number, id: string) {
  if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  change(n,id)
  if (id) focusDetail()
}
async function stopJob() {
  if (!stopTarget.value || stopping.value) return
  const id = stopTarget.value.id
  stopping.value = true
  stopError.value = ''
  try {
    await request('/jobs/'+encodeURIComponent(id)+'/stop?expected_state='+stopTarget.value.state,'POST',undefined,props.session.access_token)
    stopTarget.value = undefined
    await refresh()
  } catch (e) {
    const error = e as ApiError
    if (error.status === 401) emit('ended','登录已过期，请重新登录。')
    else if (error.code === 'JOB_STATE_CHANGED') {
      stopTarget.value = undefined
      actionMessage.value = error.message
      await refresh()
    } else stopError.value = error.message
  } finally { stopping.value = false }
}
function current(v: number) { return active && v === version }
async function refresh() {
  if (!active) return
  const v = ++version
  clearTimeout(timer)
  busy.value=true
  now.value=Date.now()
  const id = selected.value
  let retry = false
  const token = props.session.access_token
  function failed(e: unknown) {
    const error=e as ApiError
    if (error.status === 401) emit('ended','登录已过期，请重新登录。')
    else if (!error.status || error.status >= 500 || error.status === 429) retry=true
    return error.message
  }
  async function list() {
    try {
      const result = await request<JobPage>('/jobs?page='+page.value+'&page_size='+pageSize,'GET',undefined,token)
      if (!current(v)) return
      total.value=result.total
      if (page.value > pages.value) { change(pages.value,id,true); return }
      rows.value=result.items
      ready.value=true
      listError.value=''
    } catch (e) { if (current(v)) listError.value=failed(e) }
  }
  async function inspect() {
    if (!id) return
    const path='/jobs/'+encodeURIComponent(id)
    try {
      const value=await request<Job>(path,'GET',undefined,token)
      if (!current(v)) return
      detail.value=value
      detailError.value=''
    } catch (e) { if (current(v)) detailError.value=failed(e); return }
    // Fetch logs after observing state so a terminal snapshot includes its final log transaction.
    try {
      const records=await request<{items:JobLog[]}>(path+'/logs','GET',undefined,token)
      if (current(v)) { logs.value=records.items; logError.value='' }
    } catch (e) { if (current(v)) logError.value=failed(e) }
  }
  await Promise.all([list(),inspect()])
  if (!current(v)) return
  busy.value=false
  const running=rows.value.some(row=>inProgress(row.state)) || (detail.value && inProgress(detail.value.state))
  if (!document.hidden && (running || retry)) timer=setTimeout(refresh,retry ? 5500 : 2000)
}
function visibility() { if (document.hidden) clearTimeout(timer); else refresh() }
onMounted(() => { fromUrl(); window.addEventListener('popstate',fromUrl); document.addEventListener('visibilitychange',visibility) })
onBeforeUnmount(() => { active=false; clearTimeout(timer); window.removeEventListener('popstate',fromUrl); document.removeEventListener('visibilitychange',visibility) })
</script>
<template>
  <article class="compute-workspace">
    <section v-if="selected" class="details-card job-detail" aria-labelledby="job-detail-title">
      <div class="job-heading"><h2 id="job-detail-title" ref="detailHeading" tabindex="-1">运行详情</h2>
        <a class="text-button" :href="url(page)" @click="follow($event,page,'')">收起详情</a></div>
      <p v-if="actionMessage" class="notice" role="status">{{ actionMessage }}</p>
      <p v-if="detailError" class="notice negative" role="alert">{{ detailError }} <button type="button" class="text-button" @click="refresh">重试详情</button></p>
      <p v-if="!detail && busy" role="status" class="job-caption">正在加载详情…</p>
      <template v-if="detail">
        <div class="job-detail-name"><h3>{{ detail.name }}</h3><span class="job-state" :class="detail.state" role="status">{{ jobStatus(detail) }}</span></div>
        <p v-if="detail.state === 'accepted'" class="notice" role="status">同池前方等待 {{ detail.queue_ahead ?? '—' }} 项。{{ detail.queue_reason || '等待调度' }}。排队期间不占用资源。</p>
        <p v-if="detail.releasing" class="notice" role="status">{{ detail.end_reason === 'lease_expired' ? '租期已到，' : '' }}{{ detail.cleanup_pending ? '清理尚未得到确认，执行器将重试。' : '执行器正在清理。' }}CPU、内存和未结束作业名额仍被占用，清理确认后释放。</p>
        <p v-if="expiryNotice(detail,now)" class="expiry-note">{{ expiryNotice(detail,now) }}，请及时保存数据。</p>
        <dl class="job-metadata">
          <div><dt>运行编号</dt><dd class="mono">{{ detail.id }}</dd></div>
          <div><dt>类型</dt><dd>{{ kindLabel(detail.kind) }}</dd></div>
          <div><dt>资源池</dt><dd>{{ detail.pool_name || '历史资源池' }}</dd></div>
          <div><dt>资源规格</dt><dd>{{ detail.spec_name || '历史默认规格' }}</dd></div>
          <div><dt>执行环境</dt><dd>{{ detail.kind === 'container' ? '本机容器' : '本机 CPU 批处理' }}</dd></div>
          <div v-if="detail.product_details"><dt>产品配置</dt><dd>{{ detail.product_details.cpu_type }} · {{ detail.product_details.memory_type }} · {{ detail.product_details.scenario }}</dd></div>
          <div v-if="detail.cpu"><dt>申请资源</dt><dd>{{ detail.cpu }} 核 / {{ memory(detail.memory_mb) }}</dd></div>
          <template v-if="detail.kind === 'container'">
            <div><dt>申请镜像</dt><dd>{{ detail.requested_image || '未指定' }}</dd></div>
            <div><dt>实际运行镜像</dt><dd>{{ detail.image || '未记录' }}</dd></div>
            <div><dt>租期</dt><dd>{{ leaseText(detail) }}</dd></div>
            <div><dt>到期时间（北京时间）</dt><dd>{{ detail.expires_at ? beijingTime(detail.expires_at) : detail.state === 'accepted' ? '实际启动后计算' : detail.lease_unit ? '—' : '历史实例未设到期时间' }}</dd></div>
          </template>
          <template v-else>
            <div><dt>作业模板</dt><dd>{{ templateLabel(detail.template || 'prime_count') }}</dd></div>
            <div v-if="detail.limit"><dt>{{ detail.template === 'cpu_benchmark' ? '基准负载' : '计算上限' }}</dt><dd>{{ number.format(detail.limit) }}</dd></div>
            <div><dt>执行时限</dt><dd>{{ detail.timeout_seconds == null ? '历史记录未保存' : detail.timeout_seconds+' 秒' }}</dd></div>
          </template>
          <div><dt>提交时间（北京时间）</dt><dd>{{ beijingTime(detail.created_at) }}</dd></div>
          <div><dt>开始时间（北京时间）</dt><dd>{{ beijingTime(detail.started_at) }}</dd></div>
          <div v-if="detail.ended_at"><dt>结束时间（北京时间）</dt><dd>{{ beijingTime(detail.ended_at) }}</dd></div>
          <div v-if="detail.ended_at && detail.end_reason"><dt>结束原因</dt><dd>{{ reasons[detail.end_reason] }}</dd></div>
          <div v-if="detail.replaces_job_id"><dt>原排队申请</dt><dd><a class="table-link" :href="url(page,detail.replaces_job_id)" @click="follow($event,page,detail.replaces_job_id)">查看原记录</a></dd></div>
        </dl>
        <div class="compute-actions">
          <ElButton v-if="detail.kind === 'container' && detail.state === 'running'" disabled>打开终端（暂未接入）</ElButton>
          <ElButton v-if="detail.kind === 'slurm'" :loading="exporting" @click="downloadScript">下载 .sbatch 脚本</ElButton>
          <ElButton v-if="detail.state === 'accepted' || pending" @click="openReplace">{{ pending ? '查看更换结果' : '更换规格' }}</ElButton>
          <ElButton v-if="inProgress(detail.state) && !detail.releasing" @click="stopTarget=detail; stopError=''">{{ stopLabel(detail) }}</ElButton>
          <a v-if="!inProgress(detail.state)" class="table-link" :href="reopenUrl(detail)">{{ detail.kind === 'container' ? '重新开通' : '重新提交' }}</a>
        </div>
        <p v-if="exportError" role="alert" class="notice negative">{{ exportError }}</p>
        <div v-if="detail.result || detail.error || detail.kind !== 'container'" class="job-output"><h3>运行结果</h3>
          <dl v-if="detail.result" class="result-strip">
            <div v-for="(value,key) in detail.result" :key="key"><dt>{{ key === 'limit' && detail.template === 'cpu_benchmark' ? '基准负载' : resultLabel(key) }}</dt><dd>{{ typeof value === 'number' ? number.format(value) : value }}</dd></div>
          </dl>
          <p v-else-if="detail.state === 'failed'" class="notice negative" role="alert">{{ detail.error || '作业执行失败，请查看运行日志。' }}</p>
          <p v-else class="job-caption">{{ inProgress(detail.state) ? '等待作业完成后显示结果。' : '此次运行未返回计算结果。' }}</p>
        </div>
        <div class="job-output"><h3>运行日志</h3>
          <p v-if="logError" class="notice negative" role="alert">{{ logError }} <button type="button" class="text-button" @click="refresh">重试日志</button></p>
          <ol v-if="logs.length" class="job-logs" aria-label="运行日志记录">
            <li v-for="line in logs" :key="line.sequence"><time :datetime="line.recorded_at">{{ beijingTime(line.recorded_at) }}</time><span>{{ line.stream }}</span><pre>{{ line.text }}</pre></li>
          </ol>
          <p v-else-if="!logError" class="job-caption">{{ busy ? '正在读取日志…' : '暂无日志。' }}</p>
        </div>
      </template>
    </section>
      <section class="details-card job-list-card" aria-label="我的作业与实例">
        <div class="job-heading"><h2>我的运行</h2><ElButton :disabled="busy" @click="refresh">刷新列表</ElButton></div>
        <p v-if="listError" class="notice negative" role="alert">{{ listError }} <button type="button" class="text-button" @click="refresh">重试</button></p>
        <p v-if="!ready && busy" class="jobs-empty" role="status">正在加载记录…</p>
        <p v-else-if="ready && !rows.length" class="jobs-empty">尚无作业或实例。</p>
        <table v-if="rows.length" class="directory-table jobs-table">
          <caption class="sr-only">我的作业与容器实例</caption>
          <thead><tr><th scope="col">名称</th><th scope="col">类型</th><th scope="col">状态</th><th scope="col">提交时间（北京时间）</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.id" :class="{chosen:selected === row.id}">
            <td data-label="名称"><a class="table-link" :href="url(page,row.id)" :aria-current="selected === row.id ? 'true' : undefined" @click="follow($event,page,row.id)">{{ row.name }}</a></td>
            <td data-label="类型">{{ kindLabel(row.kind) }}</td>
            <td data-label="状态"><span class="job-state" :class="row.state">{{ jobStatus(row) }}</span><small v-if="expiryNotice(row,now)" class="expiry-note">{{ expiryNotice(row,now) }}</small></td>
            <td data-label="提交时间"><time :datetime="row.created_at">{{ beijingTime(row.created_at) }}</time></td>
          </tr></tbody>
        </table>
        <div v-if="ready" class="directory-footer"><span>共 {{ total }} 条记录</span>
          <nav v-if="pages > 1" aria-label="作业分页"><a v-if="page>1" class="page-link" :href="url(page-1)" @click="follow($event,page-1,'')">上一页</a>
            <span>{{ page }} / {{ pages }}</span><a v-if="page<pages" class="page-link" :href="url(page+1)" @click="follow($event,page+1,'')">下一页</a></nav>
        </div>
      </section>

    <ElDialog :model-value="!!stopTarget" :title="stopTarget ? stopLabel(stopTarget) : ''" width="min(460px, 92vw)" :close-on-click-modal="false" :show-close="!stopping" :close-on-press-escape="!stopping" @update:model-value="open => { if (!open) stopTarget=undefined }">
      <template v-if="stopTarget">
        <p v-if="stopTarget.state === 'accepted'" class="dialog-copy">取消「{{ stopTarget.name }}」的排队申请？取消后将失去当前队列位置。</p>
        <p v-else-if="stopTarget.kind === 'container'" class="dialog-copy">释放「{{ stopTarget.name }}」将销毁容器，容器内临时数据会一并删除。请先确认所需数据已保存。清理完成后归还 CPU 和内存。</p>
        <p v-else class="dialog-copy">取消「{{ stopTarget.name }}」将结束本次计算，执行器清理完成后归还 CPU 和内存。</p>
      </template>
      <p v-if="stopError" role="alert" class="notice negative">{{ stopError }}</p>
      <template #footer><ElButton :disabled="stopping" @click="stopTarget=undefined">返回</ElButton><ElButton class="critical-button" :loading="stopping" @click="stopJob">确认{{ stopTarget ? stopLabel(stopTarget) : '' }}</ElButton></template>
    </ElDialog>
    <ElDialog v-model="replaceOpen" title="更换排队规格" width="min(510px, 92vw)" :close-on-click-modal="false" :show-close="!changing" :close-on-press-escape="!changing">
      <p class="dialog-copy">确认前保留「{{ detail?.name }}」的原队列位置。更换成功后将取消原申请，使用新规格按新的提交时间排队。</p>
      <p v-if="pending" class="job-caption">已发起更换请求。可使用相同提交标识查询结果或重试。</p>
      <div v-else class="field dialog-fields"><label for="replacement-spec">新资源规格</label>
        <select id="replacement-spec" v-model="replacementSpec" :disabled="changing">
          <option disabled value="">选择其他规格</option>
          <option v-for="spec in alternatives" :key="spec.id" :value="spec.id">{{ spec.name }} · {{ spec.cpu }} 核 / {{ memory(spec.memory_mb) }} · {{ poolFor(spec)?.name }} · {{ fits(poolFor(spec),spec) ? '当前可申请' : '需排队' }}</option>
        </select><small v-if="!alternatives.length">当前没有其他可接单的规格。</small></div>
      <template v-if="previousSpec && replacement && !pending">
        <p class="job-caption">提交时「{{ previousSpec.name }}」为 {{ previousSpec.cpu }} 核 / {{ memory(previousSpec.memory_mb) }}。请核对当前规格。</p>
        <label class="compute-check"><input type="checkbox" :checked="confirmedSnapshot === displayedSnapshot" @change="confirmedSnapshot = ($event.target as HTMLInputElement).checked ? displayedSnapshot : ''">确认当前规格「{{ replacement.name }}」</label>
      </template>
      <p v-if="replaceError" role="alert" class="notice negative">{{ replaceError }}</p>
      <template #footer><ElButton :disabled="changing" @click="replaceOpen=false">返回</ElButton><ElButton type="primary" :loading="changing" :disabled="!replacementSpec || (!pending && (!replacement || (!!previousSpec && confirmedSnapshot !== displayedSnapshot)))" @click="replaceQueued">{{ pending && !changing ? '重试并查看结果' : '确认更换规格' }}</ElButton></template>
    </ElDialog>
  </article>
</template>
<style scoped>
.expiry-note { display: block; margin: .45rem 0; font-size: .86rem; font-weight: 600; color: #895014; }
</style>
