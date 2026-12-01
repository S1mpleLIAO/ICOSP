<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import BrandMark from './BrandMark.vue'
import Field from './Field.vue'
import { ApiError, request, type Profile, type Session } from './api'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ ended: [message?: string] }>()
const fields = [
  { key: 'display_name', label: '昵称', max: 80, complete: 'nickname' },
  { key: 'full_name', label: '姓名', max: 80, complete: 'name' },
  { key: 'phone', label: '联系电话', max: 32, complete: 'tel' },
  { key: 'organization', label: '单位', max: 128, complete: 'organization' },
  { key: 'department', label: '部门', max: 128, complete: 'off' },
] as const
type Key = typeof fields[number]['key']
const profile = ref<Profile>()
const draft = reactive<Record<Key, string>>({ display_name: '', full_name: '', phone: '', organization: '', department: '' })
const editing = ref(false)
const conflict = ref(false)
const refreshNeeded = ref(false)
const busy = ref(false)
const feedback = ref('')
const failed = ref(false)
const errors = ref<Partial<Record<Key, string>>>({})
const confirmAction = ref<'cancel' | 'logout' | null>(null)
const editButton = ref<{ ref?: HTMLElement }>()
let active = true
const changes = computed(() => fields.filter(({key}) => profile.value && draft[key].trim() !== (profile.value[key] ?? '')))
const dirty = computed(() => editing.value && changes.value.length > 0)

function report(text: string, error = false) {
  feedback.value = text
  failed.value = error
}
function handleError(e: unknown) {
  const error = e as ApiError
  if (error.status === 401) emit('ended', '登录已过期，请重新登录。')
  else report(error.message, true)
}
function fillDraft(data: Profile) {
  for (const {key} of fields) draft[key] = data[key] ?? ''
}
async function fetchProfile() {
  return request<Profile>('/me/profile', 'GET', undefined, props.session.access_token)
}
async function loadProfile(keepDraft = false) {
  if (busy.value) return
  busy.value = true
  const unsaved = keepDraft ? changes.value.map(({key}) => [key, draft[key]] as const) : []
  try {
    const latest = await fetchProfile()
    if (!active) return
    profile.value = latest
    fillDraft(latest)
    for (const [key, value] of unsaved) draft[key] = value
    conflict.value = false
    refreshNeeded.value = false
    report(keepDraft ? '已载入最新资料并保留你的修改，请核对后保存。' : '')
  } catch (e) { if (active) handleError(e) }
  finally { busy.value = false }
}
function startEditing() {
  if (!profile.value) return
  fillDraft(profile.value)
  editing.value = true
  errors.value = {}
  report('')
  nextTick(() => document.getElementById('display_name')?.focus())
}
function finishEditing() {
  editing.value = false
  errors.value = {}
  conflict.value = false
  report('')
  nextTick(() => editButton.value?.ref?.focus())
}
async function save() {
  if (busy.value || !profile.value || !dirty.value || conflict.value) return
  errors.value = {}
  for (const {key, max, label} of fields) {
    if (key === 'display_name' && !draft[key].trim()) errors.value[key] = '请输入昵称。'
    else if ([...draft[key].trim()].length > max) errors.value[key] = label + '最多可输入 ' + max + ' 个字符。'
  }
  const first = Object.keys(errors.value)[0]
  if (first) { nextTick(() => document.getElementById(first)?.focus()); return }
  busy.value = true
  report('')
  try {
    const patch = Object.fromEntries(changes.value.map(({key}) => [key, draft[key].trim() || null]))
    await request('/me/profile', 'PATCH', {profile_rev: profile.value.profile_rev, ...patch}, props.session.access_token)
    if (!active) return
    finishEditing()
    refreshNeeded.value = true
    const latest = await fetchProfile()
    if (!active) return
    profile.value = latest
    fillDraft(latest)
    refreshNeeded.value = false
    report('个人资料已保存。')
  } catch (e) {
    if (!active) return
    const error = e as ApiError
    if (error.status === 409 && error.code === 'PROFILE_CONFLICT') {
      conflict.value = true
      report('资料已在其他会话中更新。请载入最新资料，核对你的修改后再保存。', true)
    } else if (refreshNeeded.value && error.status !== 401) report('个人资料已保存，刷新时连接失败。请重新加载资料。', true)
    else if (fields.some(({key}) => key === error.field)) {
      errors.value = { [error.field]: error.message }
      nextTick(() => document.getElementById(error.field)?.focus())
    } else handleError(e)
  } finally { busy.value = false }
}
async function logout() {
  if (busy.value) return
  busy.value = true
  try {
    await request('/auth/sessions/current', 'DELETE', undefined, props.session.access_token)
    if (active) emit('ended')
  } catch (e) { if (active) handleError(e) }
  finally { busy.value = false }
}
function act(action: 'cancel' | 'logout') {
  if (dirty.value) confirmAction.value = action
  else if (action === 'logout') logout()
  else finishEditing()
}
function discard() {
  const action = confirmAction.value
  confirmAction.value = null
  if (action === 'logout') logout()
  else finishEditing()
}
function guardUnload(event: BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = '' }
}
onMounted(() => { loadProfile(); window.addEventListener('beforeunload', guardUnload) })
onBeforeUnmount(() => { active = false; window.removeEventListener('beforeunload', guardUnload) })
</script>

<template>
  <div class="workspace">
    <header class="topbar">
      <div class="brand-stack"><div class="wordmark"><BrandMark/> ICOSP</div><span>智算运营调度系统</span></div>
      <button type="button" class="signout" :disabled="busy" @click="act('logout')">退出登录</button>
    </header>
    <main class="profile-main">
      <h1>个人资料</h1>
      <p class="lead">查看账户信息，维护你的姓名、联系方式和所属单位。</p>
      <div v-if="feedback" class="notice" :class="{ negative: failed }" :role="failed ? 'alert' : 'status'">
        {{ feedback }}
        <button v-if="conflict" type="button" class="text-button" :disabled="busy" @click="loadProfile(true)">载入最新资料</button>
        <button v-else-if="refreshNeeded || !profile" type="button" class="text-button" :disabled="busy" @click="loadProfile()">重新加载资料</button>
      </div>
      <p v-if="!profile && busy" class="notice" role="status">正在加载个人资料…</p>
      <div v-if="profile" class="profile-layout">
        <aside class="account-card">
          <div class="avatar" aria-hidden="true">{{ [...profile.display_name][0] }}</div>
          <div><h2>{{ profile.display_name }}</h2><span v-if="profile.is_superadmin" class="role-badge">超级管理员</span></div>
          <dl class="account-info">
            <dt>{{ profile.verified_email ? '已验证邮箱' : '邮箱' }}</dt><dd>{{ profile.verified_email || '未绑定' }}</dd>
            <dt>用户 ID</dt><dd class="mono">{{ profile.user_id }}</dd>
            <template v-if="profile.avatar_ref"><dt>头像引用</dt><dd>{{ profile.avatar_ref }}</dd></template>
          </dl>
        </aside>
        <section class="details-card">
          <div class="card-heading"><h2>{{ editing ? '编辑基本资料' : '基本资料' }}</h2>
            <ElButton v-if="!editing" ref="editButton" :disabled="busy || refreshNeeded" @click="startEditing">编辑资料</ElButton>
          </div>
          <form v-if="editing" novalidate @submit.prevent="save" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
            <fieldset class="profile-fields" :disabled="busy">
              <div v-for="field in fields" :key="field.key">
                <Field v-model="draft[field.key]" :name="field.key" :label="field.label" :required="field.key === 'display_name'"
                  :type="field.key === 'phone' ? 'tel' : 'text'" :autocomplete="field.complete" :error="errors[field.key]" />
                <small v-if="changes.some(({key}) => key === field.key) && feedback.startsWith('已载入最新资料')" class="server-value">服务器当前值：{{ profile[field.key] || '未填写' }}</small>
              </div>
            </fieldset>
            <div class="actions">
              <ElButton :disabled="busy" @click="act('cancel')">取消</ElButton>
              <ElButton type="primary" native-type="submit" :loading="busy" :disabled="!dirty || conflict">保存修改</ElButton>
            </div>
          </form>
          <dl v-else class="profile-values">
            <div v-for="field in fields" :key="field.key"><dt>{{ field.label }}</dt>
              <dd :class="{ empty: !profile[field.key] }">{{ profile[field.key] || '未填写' }}</dd></div>
          </dl>
        </section>
      </div>
    </main>
    <ElDialog :model-value="!!confirmAction" title="放弃未保存的修改？" width="min(420px, 92vw)" align-center
      :close-on-click-modal="false" @update:model-value="confirmAction = null">
      当前对个人资料的修改尚未保存。
      <template #footer>
        <ElButton autofocus @click="confirmAction = null">继续编辑</ElButton>
        <ElButton @click="discard">{{ confirmAction === 'logout' ? '放弃修改并退出' : '放弃修改' }}</ElButton>
      </template>
    </ElDialog>
  </div>
</template>
