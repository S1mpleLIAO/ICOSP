<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request, type Session } from './api'
import { moment } from './dateFormat'
import { inProgress, kindLabel, memory, number, resultLabel, states, templateLabel, type Job, type JobLog, type JobPage } from './computeJobs'

const props = defineProps<{session: Session}>()
const emit = defineEmits<{ended:[message:string]}>()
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
  if (id !== selected.value) { exportError.value=''; detail.value=undefined; logs.value=[]; detailError.value=logError.value='' }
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
    await request('/jobs/'+encodeURIComponent(id)+'/stop','POST',undefined,props.session.access_token)
    stopTarget.value = undefined
    await refresh()
  } catch (e) {
    const error = e as ApiError
    if (error.status === 401) emit('ended','登录已过期，请重新登录。')
    else stopError.value = error.message
  } finally { stopping.value = false }
}
function current(v: number) { return active && v === version }
async function refresh() {
  if (!active) return
  const v = ++version
  clearTimeout(timer)
  busy.value=true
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
      <section class="details-card job-list-card" aria-label="我的作业与实例">
        <div class="job-heading"><h2>运行记录</h2><ElButton :disabled="busy" @click="refresh">刷新列表</ElButton></div>
        <p v-if="listError" class="notice negative" role="alert">{{ listError }} <button type="button" class="text-button" @click="refresh">重试</button></p>
        <p v-if="!ready && busy" class="jobs-empty" role="status">正在加载记录…</p>
        <p v-else-if="ready && !rows.length" class="jobs-empty">尚无作业或实例。</p>
        <table v-if="rows.length" class="directory-table jobs-table">
          <caption class="sr-only">我的作业与容器实例</caption>
          <thead><tr><th scope="col">名称</th><th scope="col">类型</th><th scope="col">状态</th><th scope="col">提交时间</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.id" :class="{chosen:selected === row.id}">
            <td data-label="名称"><a class="table-link" :href="url(page,row.id)" :aria-current="selected === row.id ? 'true' : undefined" @click="follow($event,page,row.id)">{{ row.name }}</a></td>
            <td data-label="类型">{{ kindLabel(row.kind) }}</td>
            <td data-label="状态"><span class="job-state" :class="row.state">{{ states[row.state] }}</span></td>
            <td data-label="提交时间"><time :datetime="row.created_at">{{ moment(row.created_at) }}</time></td>
          </tr></tbody>
        </table>
        <div v-if="ready" class="directory-footer"><span>共 {{ total }} 条记录</span>
          <nav v-if="pages > 1" aria-label="作业分页"><a v-if="page>1" class="page-link" :href="url(page-1)" @click="follow($event,page-1,'')">上一页</a>
            <span>{{ page }} / {{ pages }}</span><a v-if="page<pages" class="page-link" :href="url(page+1)" @click="follow($event,page+1,'')">下一页</a></nav>
        </div>
      </section>
    <section v-if="selected" class="details-card job-detail" aria-labelledby="job-detail-title">
      <div class="job-heading"><h2 id="job-detail-title" ref="detailHeading" tabindex="-1">运行详情</h2>
        <a class="text-button" :href="url(page)" @click="follow($event,page,'')">收起详情</a></div>
      <p v-if="detailError" class="notice negative" role="alert">{{ detailError }} <button type="button" class="text-button" @click="refresh">重试详情</button></p>
      <p v-if="!detail && busy" role="status" class="job-caption">正在加载详情…</p>
      <template v-if="detail">
        <div class="job-detail-name"><h3>{{ detail.name }}</h3><span class="job-state" :class="detail.state" role="status">{{ states[detail.state] }}</span></div>
        <dl class="job-metadata">
          <div><dt>作业编号</dt><dd class="mono">{{ detail.id }}</dd></div>
          <div><dt>类型</dt><dd>{{ kindLabel(detail.kind) }}</dd></div>
          <div><dt>资源规格</dt><dd>{{ detail.spec_name || '历史默认规格' }}</dd></div>
          <div><dt>执行环境</dt><dd>本机 CPU</dd></div>
          <div v-if="detail.cpu"><dt>申请资源</dt><dd>{{ detail.cpu }} 核 · {{ memory(detail.memory_mb) }}</dd></div>
          <div v-if="detail.kind !== 'container'"><dt>作业模板</dt><dd>{{ templateLabel(detail.template || 'prime_count') }}</dd></div>
          <div v-if="detail.kind !== 'container' && detail.limit"><dt>{{ detail.template === 'cpu_benchmark' ? '基准负载' : '计算上限' }}</dt><dd>{{ number.format(detail.limit) }}</dd></div>
          <div><dt>提交时间</dt><dd>{{ moment(detail.created_at) }}</dd></div>
          <div><dt>开始时间</dt><dd>{{ moment(detail.started_at) }}</dd></div><div><dt>结束时间</dt><dd>{{ moment(detail.ended_at) }}</dd></div>
        </dl>
        <ElButton v-if="detail.kind === 'slurm'" :loading="exporting" @click="downloadScript">下载 .sbatch 脚本</ElButton>
        <ElButton v-if="inProgress(detail.state)" :disabled="detail.stop_requested" @click="stopTarget=detail; stopError=''">{{ detail.stop_requested ? '正在结束' : (detail.kind === 'container' ? '停止实例' : '取消作业') }}</ElButton>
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
            <li v-for="line in logs" :key="line.sequence"><time :datetime="line.recorded_at">{{ moment(line.recorded_at) }}</time><span>{{ line.stream }}</span><pre>{{ line.text }}</pre></li>
          </ol>
          <p v-else-if="!logError" class="job-caption">{{ busy ? '正在读取日志…' : '暂无日志。' }}</p>
        </div>
      </template>
    </section>
  <ElDialog :model-value="!!stopTarget" :title="stopTarget?.kind === 'container' ? '停止容器实例' : '取消作业'" width="min(420px, 92vw)" :close-on-click-modal="false" :show-close="!stopping" :close-on-press-escape="!stopping" @closed="stopTarget=undefined" @update:model-value="open => { if (!open) stopTarget=undefined }">
      <p class="dialog-copy">确认结束「{{ stopTarget?.name }}」？本次运行结束后将释放占用的资源。</p>
      <p v-if="stopError" role="alert" class="notice negative">{{ stopError }}</p>
      <template #footer><ElButton :disabled="stopping" @click="stopTarget=undefined">保留运行</ElButton><ElButton class="critical-button" :loading="stopping" @click="stopJob">确认结束</ElButton></template>
    </ElDialog>
  </article>
</template>
