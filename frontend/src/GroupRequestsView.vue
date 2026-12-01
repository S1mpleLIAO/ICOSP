<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import Field from './Field.vue'
import { ApiError, request, type Session } from './api'
import type { DirectoryPage } from './directory'
import './group-requests.css'

const props = defineProps<{ session: Session; review: boolean }>()
const emit = defineEmits<{ ended: [message?: string] }>()
type Status = 'pending' | 'approved' | 'rejected'
type DirectoryGroup = { id: string; name: string; is_member: boolean; has_pending_request: boolean }
type GroupRequest = {
  id: string; kind: 'join' | 'create'; group_id: string | null; group_name: string;
  applicant_name: string; applicant_username: string; status: Status; reason: string | null; review_note: string | null;
  created_at: string; reviewed_at: string | null
}
type Action = { kind: 'join' | 'create' | 'approve' | 'reject'; name: string; id?: string; applicant?: string }
const labels: Record<Status,string> = { pending: '待审批', approved: '已通过', rejected: '已驳回' }
const statuses: Status[] = ['pending','approved','rejected']
const actions = { join: '申请加入用户组', create: '申请创建用户组', approve: '通过申请', reject: '驳回申请' }
const params = new URLSearchParams(location.search)
const filter = params.get('status') as Status
const status: Status = statuses.includes(filter) ? filter : 'pending'
const directory = !props.review && params.get('view') !== 'requests'
const query = directory ? (params.get('q') || '').trim().slice(0,254) : ''
const parsedPage = Number(params.get('page') || 1)
const page = Number.isInteger(parsedPage) && parsedPage >= 1 && parsedPage <= 2147483647 ? parsedPage : 1
const size = 20
const draftQuery = ref(query)
const groups = ref<DirectoryGroup[]>([])
const requests = ref<GroupRequest[]>([])
const total = ref(0)
const pages = computed(() => Math.max(1,Math.ceil(total.value / size)))
const loading = ref(true)
const denied = ref(false)
const loadError = ref('')
const notice = ref('')
const editor = ref<Action>()
const groupName = ref('')
const note = ref('')
const nameError = ref('')
const noteError = ref('')
const submitError = ref('')
const stale = ref(false)
const saving = ref(false)
let active = true
onBeforeUnmount(() => { active = false })
const dateFormat = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})
function date(value: string) { return dateFormat.format(new Date(value)) }
function href(view: 'directory' | 'requests' | Status, number = 1, search = '') {
  const result = new URLSearchParams()
  if (props.review) result.set('status', view)
  else if (view === 'requests') result.set('view','requests')
  if (view === 'directory' && search.trim()) result.set('q',search.trim())
  if (number > 1) result.set('page', String(number))
  return (props.review ? '/admin/group-requests' : '/my/groups') + (result.size ? '?' + result : '')
}
const currentView = props.review ? status : directory ? 'directory' : 'requests'
function searchDirectory() { location.assign(href('directory',1,draftQuery.value)) }
function authFailure(e: unknown) {
  if (!(e instanceof ApiError)) return false
  if (e.status === 401) { emit('ended','登录已过期，请重新登录。'); return true }
  if (e.status === 403) { denied.value = true; editor.value = undefined; groups.value = []; requests.value = []; return true }
  return false
}
async function load() {
  loading.value = true
  loadError.value = ''
  const queryParams = new URLSearchParams({page:String(page),page_size:String(size)})
  try {
    if (directory) {
      if (query) queryParams.set('q',query)
      const data = await request<DirectoryPage<DirectoryGroup>>('/me/group-directory?' + queryParams,'GET',undefined,props.session.access_token)
      if (!active) return
      groups.value = data.items
      total.value = data.total
    } else {
      if (props.review) queryParams.set('status',status)
      const path = props.review ? '/admin/group-requests' : '/me/group-requests'
      const data = await request<DirectoryPage<GroupRequest>>(path + '?' + queryParams,'GET',undefined,props.session.access_token)
      if (!active) return
      requests.value = data.items
      total.value = data.total
    }
    if (page > pages.value) location.replace(href(currentView,pages.value,query))
  } catch (e) {
    if (active && !authFailure(e)) loadError.value = e instanceof Error ? e.message : '加载失败，请重试。'
  } finally { if (active) loading.value = false }
}
onMounted(load)
function openEditor(action: Action) {
  editor.value = action
  stale.value = false
  groupName.value = note.value = nameError.value = noteError.value = submitError.value = ''
  notice.value = ''
}
async function save() {
  const action = editor.value
  if (!action || saving.value || stale.value) return
  nameError.value = noteError.value = submitError.value = ''
  const name = groupName.value.trim()
  const explanation = note.value.trim()
  if (action.kind === 'create' && !name) nameError.value = '请输入组名。'
  if (action.kind === 'reject' && !explanation) noteError.value = '请填写驳回原因。'
  if (nameError.value || noteError.value) {
    await nextTick()
    document.getElementById(nameError.value ? 'requested-group-name' : 'group-request-note')?.focus()
    return
  }
  saving.value = true
  try {
    if (action.kind === 'approve' || action.kind === 'reject') {
      await request('/admin/group-requests/' + encodeURIComponent(action.id!) + '/review','POST',
        {decision:action.kind, ...(explanation && {review_note:explanation})},props.session.access_token)
    } else {
      const target = action.kind === 'create' ? {group_name:name} : {group_id:action.id}
      await request('/me/group-requests','POST',{kind:action.kind,...target,...(explanation && {reason:explanation})},props.session.access_token)
    }
    if (!active) return
    notice.value = action.kind === 'approve' ? '申请已通过。' : action.kind === 'reject' ? '申请已驳回。' : '申请已提交，可在“我的申请”中查看进度。'
    editor.value = undefined
    await load()
  } catch (e) {
    if (!active || authFailure(e)) return
    stale.value = e instanceof ApiError && ['REQUEST_REVIEWED','GROUP_NOT_FOUND','REQUEST_NOT_FOUND','ALREADY_MEMBER','REQUEST_PENDING'].includes(e.code)
    if (e instanceof ApiError && (e.field === 'group_name' || e.field === 'reason' || e.field === 'review_note')) {
      if (e.field === 'group_name') nameError.value = e.message
      else noteError.value = e.message
      await nextTick()
      document.getElementById(e.field === 'group_name' ? 'requested-group-name' : 'group-request-note')?.focus()
    } else submitError.value = e instanceof Error ? e.message : '提交失败，请重试。'
  } finally { if (active) saving.value = false }
}
</script>

<template>
  <section v-if="denied" class="details-card">
    <h1>无权访问</h1><p class="lead">当前账户无法访问此页面。</p>
    <a class="text-button" href="/profile">返回个人资料</a>
  </section>
  <div v-else class="group-requests">
    <header class="directory-title">
      <div><h1>{{ review ? '用户组申请审批' : '我的用户组' }}</h1>
        <p class="lead">{{ review ? '审核用户加入或创建用户组的申请。' : '查看已加入的用户组，或申请加入和创建用户组。' }}</p>
      </div>
      <ElButton v-if="!review" type="primary" @click="openEditor({kind:'create',name:''})">申请创建用户组</ElButton>
    </header>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <section class="details-card directory-card">
      <nav class="request-views" :aria-label="review ? '审批状态' : '用户组视图'">
        <template v-if="review">
          <a v-for="value in statuses" :key="value" :href="href(value)" :aria-current="value === status ? 'page' : undefined">{{ labels[value] }}</a>
        </template>
        <template v-else>
          <a :href="href('directory')" :aria-current="directory ? 'page' : undefined">用户组目录</a>
          <a :href="href('requests')" :aria-current="!directory ? 'page' : undefined">我的申请</a>
        </template>
      </nav>
      <form v-if="directory" class="directory-search" role="search" novalidate @submit.prevent="searchDirectory">
        <label class="sr-only" for="group-request-search">搜索组名</label>
        <input id="group-request-search" v-model="draftQuery" type="search" maxlength="254" placeholder="搜索组名">
        <ElButton native-type="submit">搜索</ElButton>
        <a v-if="query" class="text-button" :href="href('directory')">清除</a>
      </form>
      <p v-if="loading" class="directory-empty" role="status">正在加载…</p>
      <p v-else-if="loadError" class="notice negative" role="alert">{{ loadError }} <button type="button" class="text-button" @click="load">重试</button></p>
      <p v-else-if="!total" class="directory-empty">{{ directory ? (query ? '没有匹配的用户组。' : '暂无用户组，可申请创建。') : review ? '暂无' + labels[status] + '申请。' : '你还没有提交过申请。' }}</p>
      <template v-else>
        <table v-if="directory" class="directory-table">
          <caption class="sr-only">用户组目录</caption>
          <thead><tr><th scope="col">组名</th><th scope="col">我的状态</th><th scope="col">操作</th></tr></thead>
          <tbody><tr v-for="row in groups" :key="row.id">
            <td data-label="组名"><strong>{{ row.name }}</strong></td>
            <td data-label="我的状态"><span class="request-status" :class="row.is_member ? 'approved' : row.has_pending_request ? 'pending' : 'available'">
              {{ row.is_member ? '已加入' : row.has_pending_request ? '待审批' : '可加入' }}</span></td>
            <td data-label="操作"><button v-if="!row.is_member && !row.has_pending_request" type="button" class="text-button" @click="openEditor({kind:'join',name:row.name,id:row.id})">申请加入</button>
              <a v-else-if="row.has_pending_request && !row.is_member" class="text-button" :href="href('requests')">查看申请</a><span v-else class="subtle">—</span></td>
          </tr></tbody>
        </table>
        <table v-else class="directory-table">
          <caption class="sr-only">{{ review ? '用户组申请审批' : '我的申请' }}</caption>
          <thead><tr><th scope="col">用户组 / 类型</th><th v-if="review" scope="col">申请人</th><th scope="col">申请与处理记录</th><th scope="col">状态</th><th v-if="review && status === 'pending'" scope="col">操作</th></tr></thead>
          <tbody><tr v-for="row in requests" :key="row.id">
            <td data-label="用户组 / 类型"><div class="name-cell"><strong>{{ row.group_name }}</strong><small>{{ row.kind === 'create' ? '创建用户组' : '加入用户组' }}</small></div></td>
            <td v-if="review" data-label="申请人"><div class="name-cell"><strong>{{ row.applicant_name }}</strong><small v-if="row.applicant_username !== row.applicant_name">{{ row.applicant_username }}</small></div></td>
            <td data-label="申请记录"><div class="request-history">
              <time :datetime="row.created_at">{{ date(row.created_at) }} 提交</time>
              <span v-if="row.reason">申请理由：{{ row.reason }}</span>
              <time v-if="row.reviewed_at" :datetime="row.reviewed_at">{{ date(row.reviewed_at) }} {{ labels[row.status] }}</time>
              <span v-if="row.review_note">{{ row.status === 'rejected' ? '驳回原因' : '审批备注' }}：{{ row.review_note }}</span>
            </div></td>
            <td data-label="状态"><span class="request-status" :class="row.status">{{ labels[row.status] }}</span></td>
            <td v-if="review && status === 'pending'" data-label="操作"><div class="request-actions">
              <button type="button" class="text-button" @click="openEditor({kind:'approve',name:row.group_name,id:row.id,applicant:row.applicant_username})">通过</button>
              <button type="button" class="text-button" @click="openEditor({kind:'reject',name:row.group_name,id:row.id,applicant:row.applicant_username})">驳回</button>
            </div></td>
          </tr></tbody>
        </table>
        <footer class="directory-footer"><span>共 {{ total }} {{ directory ? '个用户组' : '条申请' }}</span>
          <nav v-if="pages > 1" aria-label="列表分页">
            <a v-if="page > 1" class="page-link" :href="href(currentView,page-1,query)">上一页</a>
            <span>{{ page }} / {{ pages }}</span>
            <a v-if="page < pages" class="page-link" :href="href(currentView,page+1,query)">下一页</a>
          </nav>
        </footer>
      </template>
    </section>
    <ElDialog v-if="editor" :model-value="true" :title="actions[editor.kind]" width="min(500px,94vw)" align-center
      :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @update:model-value="!saving && (editor = undefined)">
      <form id="group-request-editor" class="dialog-fields" novalidate @submit.prevent="save">
        <Field v-if="editor.kind === 'create'" v-model="groupName" name="requested-group-name" label="组名" required :maxlength="128" autocomplete="off" :disabled="saving" :error="nameError"/>
        <p v-else class="dialog-copy">{{ editor.applicant ? editor.applicant + ' 申请的用户组' : '目标用户组' }}：<strong>{{ editor.name }}</strong></p>
        <div class="field request-note"><label for="group-request-note">
          {{ editor.kind === 'reject' ? '驳回原因' : editor.kind === 'approve' ? '审批备注（选填）' : '申请理由（选填）' }}</label>
          <textarea id="group-request-note" class="resize-none" v-model="note" rows="5" maxlength="500" :required="editor.kind === 'reject'"
            :disabled="saving" :aria-invalid="!!noteError" :aria-describedby="noteError ? 'request-note-error' : undefined"></textarea>
          <small v-if="noteError" id="request-note-error" class="field-error">{{ noteError }}</small>
        </div>
        <p v-if="submitError" class="notice negative" role="alert">{{ submitError }}</p>
      </form>
      <template #footer>
        <ElButton v-if="stale" type="primary" @click="editor = undefined; load()">关闭并刷新列表</ElButton>
        <template v-else>
        <ElButton :disabled="saving" @click="editor = undefined">取消</ElButton>
        <ElButton native-type="submit" form="group-request-editor" type="primary" :class="{'critical-button':editor.kind === 'reject'}" :loading="saving">
          {{ review ? actions[editor.kind] : '提交申请' }}</ElButton>
        </template>
      </template>
    </ElDialog>
  </div>
</template>
