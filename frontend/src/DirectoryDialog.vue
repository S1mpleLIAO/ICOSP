<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import Field from './Field.vue'
import { ApiError, request } from './api'
import { listing, type ManagementAction, type DirectoryPage, type DirectoryUser, type Group } from './directory'

const props = defineProps<{ action: ManagementAction; token: string }>()
const emit = defineEmits<{ close: []; saved: [message: string, createdId?: string]; ended: []; denied: [] }>()
const action = props.action
const groupName = ref(action.kind === 'rename' ? action.group.name : '')
const query = ref('')
const submittedQuery = ref('')
const results = ref<DirectoryPage<DirectoryUser>>()
const selected = ref<DirectoryUser>()
const error = ref('')
const nameError = ref('')
const busy = ref(false)
const searching = ref(false)
let active = true
onBeforeUnmount(() => { active = false })
const labels = { create:'创建用户组',rename:'修改组名',add:'添加成员',status:'',remove:'移出成员' }
const title = computed(() => action.kind === 'status' ? (action.user.enabled ? '停用用户' : '启用用户') : labels[action.kind])
function failure(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended')
  else if (problem.status === 403) emit('denied')
  else if (problem.field === 'name') {
    nameError.value = problem.message
    nextTick(() => document.getElementById('group_name')?.focus())
  } else error.value = problem.message
}
async function lookup(page = 1) {
  if (busy.value || searching.value) return
  if (page === 1) submittedQuery.value = query.value.trim()
  searching.value = true
  error.value = ''
  selected.value = undefined
  try {
    const data = await request<DirectoryPage<DirectoryUser>>('/users' + listing(submittedQuery.value,page,5),'GET',undefined,props.token)
    if (active) results.value = data
  } catch (e) { if (active) { results.value = undefined; failure(e) } }
  finally { searching.value = false }
}
async function save() {
  if (busy.value || searching.value) return
  const name = groupName.value.trim()
  nameError.value = error.value = ''
  if ((action.kind === 'create' || action.kind === 'rename') && (!name || [...name].length > 128)) {
    nameError.value = '请输入 1 至 128 个字符的组名。'
    nextTick(() => document.getElementById('group_name')?.focus())
    return
  }
  busy.value = true
  try {
    let message: string
    let createdId: string | undefined
    if (action.kind === 'create') {
      const group = await request<Group>('/groups','POST',{name},props.token)
      message = '用户组已创建。'
      createdId = group.id
    } else if (action.kind === 'rename') {
      await request('/groups/'+encodeURIComponent(action.group.id),'PATCH',{name},props.token)
      message = '组名已更新。'
    } else if (action.kind === 'status') {
      await request('/users/'+encodeURIComponent(action.user.id),'PATCH',{enabled:!action.user.enabled},props.token)
      message = action.user.enabled ? '用户已停用。' : '用户已启用。'
    } else {
      const user = action.kind === 'add' ? selected.value : action.user
      if (!user) return
      const path = '/groups/'+encodeURIComponent(action.group.id)+'/members/'+encodeURIComponent(user.id)
      await request(path,action.kind === 'add' ? 'PUT' : 'DELETE',undefined,props.token)
      message = action.kind === 'add' ? '成员已添加。' : '成员已移出。'
    }
    if (active) emit('saved',message,createdId)
  } catch (e) { if (active) failure(e) }
  finally { busy.value = false }
}
</script>
<template>
  <ElDialog :model-value="true" :title="title" width="min(500px, 94vw)" align-center
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @update:model-value="!busy && $emit('close')">
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <form v-if="action.kind === 'create' || action.kind === 'rename'" id="directory-editor" novalidate @submit.prevent="save">
      <Field v-model="groupName" name="group_name" label="组名" autocomplete="off" required :disabled="busy" :error="nameError"/>
    </form>
    <p v-else-if="action.kind === 'status'" class="dialog-copy">确认{{ action.user.enabled ? '停用' : '启用' }}“{{ action.user.display_name }}（{{ action.user.username }}）”？
      {{ action.user.enabled ? '该用户的现有会话将失效，并且无法再次登录。' : '该用户将可以重新登录。' }}</p>
    <p v-else-if="action.kind === 'remove'" class="dialog-copy">将“{{ action.user.display_name }}（{{ action.user.username }}）”移出“{{ action.group.name }}”？</p>
    <div v-else-if="action.kind === 'add'">
      <form class="directory-search" novalidate @submit.prevent="lookup()">
        <label class="sr-only" for="candidate-q">查找可添加的用户</label>
        <input id="candidate-q" type="search" v-model="query" maxlength="254" placeholder="用户名、昵称或邮箱" :disabled="searching || busy"/>
        <ElButton native-type="submit" :disabled="busy" :loading="searching">查找用户</ElButton>
      </form>
      <p v-if="!results" class="dialog-hint">查找用户后，选择一位加入“{{ action.group.name }}”。</p>
      <p v-else-if="!results.items.length" class="directory-empty">没有匹配的用户。</p>
      <fieldset v-else class="candidate-list" :disabled="busy || searching">
        <legend class="sr-only">选择成员</legend>
        <label v-for="user in results.items" :key="user.id"><input type="radio" name="candidate" :checked="user.id === selected?.id" @change="selected = user"/>
          <span><strong>{{ user.display_name }}</strong><small>{{ user.username }} · {{ user.email || '未绑定邮箱' }}</small></span>
        </label>
      </fieldset>
      <div v-if="results && results.total > results.page_size" class="candidate-pages">
        <ElButton :disabled="results.page <= 1 || busy || searching" @click="lookup(results.page - 1)">上一页</ElButton>
        <span>{{ results.page }} / {{ Math.ceil(results.total / results.page_size) }}</span>
        <ElButton :disabled="results.page * results.page_size >= results.total || busy || searching" @click="lookup(results.page + 1)">下一页</ElButton>
      </div>
    </div>
    <template #footer><ElButton :disabled="busy" @click="$emit('close')">取消</ElButton>
      <ElButton type="primary" :class="{ 'critical-button': (action.kind === 'status' && action.user.enabled) || action.kind === 'remove' }"
        :disabled="searching || (action.kind === 'add' && !selected)" :loading="busy" @click="save">{{ title }}</ElButton>
    </template>
  </ElDialog>
</template>
