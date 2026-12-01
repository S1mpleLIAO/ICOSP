<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, newKey, request } from './api'
import { appKindName, type AgentApp, type AppKind } from './agentApps'
import { moment } from './dateFormat'
import Field from './Field.vue'
import { agentHome } from './navigation'

const props = defineProps<{ appId?: string; token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const app = ref<AgentApp>()
const kind = ref<AppKind>('agent')
const name = ref('')
const description = ref('')
const busy = ref(false)
const missing = ref(false)
const conflict = ref(false)
const reviewed = ref(false)
const feedback = ref('')
const error = ref('')
const nameError = ref('')
const descriptionError = ref('')
const confirmLeave = ref(false)
let pendingLeave: (() => void) | undefined
let creation: { payload: string; key: string } | undefined

const changedName = computed(() => name.value !== (app.value?.name ?? ''))
const changedDescription = computed(() => description.value !== (app.value?.description ?? ''))
const dirty = computed(() => changedName.value || changedDescription.value || (!app.value && !props.appId && kind.value !== 'agent'))
const path = '/agent-apps' + (props.appId ? '/' + encodeURIComponent(props.appId) : '')

function fill(value: AgentApp) {
  app.value = value
  kind.value = value.kind
  name.value = value.name
  description.value = value.description
}
function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
  else if (problem.status === 404 || problem.status === 403) {
    missing.value = true
    error.value = '找不到此应用，或当前账户无权访问。'
  } else error.value = problem.message
}
async function load(keepDraft = false) {
  if (busy.value || !props.appId) return
  busy.value = true
  error.value = ''
  const previousName = changedName.value ? name.value : undefined
  const previousDescription = changedDescription.value ? description.value : undefined
  try {
    const latest = await request<AgentApp>(path, 'GET', undefined, props.token)
    fill(latest)
    if (keepDraft) {
      if (previousName !== undefined) name.value = previousName
      if (previousDescription !== undefined) description.value = previousDescription
      reviewed.value = true
      feedback.value = '已载入最新版本并保留你的修改，请核对后保存。'
    }
    conflict.value = false
  } catch (e) { report(e) }
  finally { busy.value = false }
}
async function save() {
  if (busy.value || conflict.value || missing.value) return
  feedback.value = error.value = ''
  const title = name.value.trim()
  nameError.value = !title ? '请输入应用名称。' : [...title].length > 80 ? '应用名称最多可输入 80 个字符。' : ''
  descriptionError.value = [...description.value].length > 1000 ? '应用描述最多可输入 1000 个字符。' : ''
  if (nameError.value || descriptionError.value) {
    await nextTick()
    document.getElementById(nameError.value ? 'app-name' : 'app-description')?.focus()
    return
  }
  busy.value = true
  try {
    const fields = { name: title, description: description.value }
    if (app.value) {
      const latest = await request<AgentApp>(path, 'PATCH', { ...fields, revision: app.value.revision }, props.token)
      fill(latest)
      reviewed.value = false
      feedback.value = '草稿已保存。'
    } else {
      const body = { ...fields, kind: kind.value }
      const payload = JSON.stringify(body)
      if (creation?.payload !== payload) creation = { payload, key: newKey() }
      const created = await request<AgentApp>(path, 'POST', body, props.token, { 'Idempotency-Key': creation.key })
      fill(created)
      // Replace the creation form in history so Back returns to the list.
      location.replace('/' + agentHome + '/apps/' + encodeURIComponent(created.id))
    }
  } catch (e) {
    if (app.value && (e as ApiError).status === 409) {
      conflict.value = true
      error.value = '此草稿已在其他页面更新，请载入最新版本后核对修改。'
    } else report(e)
  } finally { busy.value = false }
}
function beforeLeave(proceed: () => void) {
  if (busy.value && dirty.value) return
  if (!dirty.value) { proceed(); return }
  pendingLeave = proceed
  confirmLeave.value = true
}
function discard() {
  if (app.value) fill(app.value)
  else { name.value = ''; description.value = ''; kind.value = 'agent' }
  confirmLeave.value = false
  const proceed = pendingLeave
  pendingLeave = undefined
  proceed?.()
}
function guardUnload(event: BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = '' }
}
defineExpose({ beforeLeave, isDirty: () => dirty.value })
onMounted(() => { if (props.appId) load(); window.addEventListener('beforeunload', guardUnload) })
onBeforeUnmount(() => window.removeEventListener('beforeunload', guardUnload))
</script>
<template>
  <header class="directory-title"><div>
    <a class="back-link" :href="'/'+agentHome">返回我的应用</a>
    <h1>{{ app?.name || (appId ? '编辑应用' : '新建应用') }}</h1>
    <p v-if="app" class="lead">{{ appKindName[app.kind] }} · 私有草稿 · 最近编辑 <time :datetime="app.updated_at">{{ moment(app.updated_at) }}</time></p>
    <p v-else-if="!appId" class="lead">选择应用类型，保存后可在「我的应用」中继续编辑。</p>
  </div></header>
  <p v-if="error" class="notice negative" role="alert">{{ error }}
    <button v-if="conflict" type="button" class="text-button" :disabled="busy" @click="load(true)">载入最新版本</button>
    <button v-else-if="appId && !app && !missing" type="button" class="text-button" :disabled="busy" @click="load()">重新加载</button>
  </p>
  <p v-if="appId && !app && busy" class="directory-empty" role="status">正在加载应用草稿…</p>
  <section v-if="(app || !appId) && !missing" class="details-card compute-card">
    <h2>基本信息</h2>
    <form class="app-form" novalidate @submit.prevent="save" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <div v-if="!appId" class="field dialog-fields"><label for="app-kind">应用类型</label>
        <select id="app-kind" v-model="kind" :disabled="busy"><option value="agent">Agent</option><option value="workflow">工作流</option></select>
      </div>
      <div><Field v-model="name" name="app-name" label="应用名称" autocomplete="off" required :disabled="busy" :error="nameError" @update:model-value="nameError=''; feedback=''"/>
        <small v-if="reviewed && changedName" class="server-value">服务器当前名称：{{ app?.name }}</small>
      </div>
      <div class="field"><label for="app-description">应用描述（选填）</label>
        <textarea id="app-description" v-model="description" rows="4" :disabled="busy" :aria-invalid="!!descriptionError" aria-describedby="app-description-hint" @input="descriptionError=''; feedback=''"></textarea>
        <small id="app-description-hint" :class="{ 'field-error': descriptionError }">{{ descriptionError || '最多 1000 个字符' }}</small>
        <small v-if="reviewed && changedDescription" class="server-value">服务器当前描述：{{ app?.description || '未填写' }}</small>
      </div>
      <div class="app-save"><ElButton native-type="submit" type="primary" :loading="busy" :disabled="conflict || (!!app && !dirty)">保存草稿</ElButton>
        <span v-if="feedback" role="status">{{ feedback }}</span>
        <span v-else-if="dirty" class="subtle">有未保存的修改</span>
      </div>
    </form>
  </section>
  <ElDialog v-model="confirmLeave" title="放弃未保存的修改？" width="min(420px, 92vw)" align-center :close-on-click-modal="false">
    离开后，本次尚未保存的应用修改将丢失。
    <template #footer>
      <ElButton autofocus @click="confirmLeave=false">继续编辑</ElButton>
      <ElButton @click="discard">放弃修改并离开</ElButton>
    </template>
  </ElDialog>
</template>
<style scoped>
.app-form { display: grid; gap: 18px; max-width: 46rem; margin-top: 20px; }
.app-form .dialog-fields { gap: 6px; }
.app-form textarea { width: 100%; min-height: 90px; resize: vertical; border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; font: inherit; line-height: 1.6; color: var(--ink); background: white; }
.app-save { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; overflow-wrap: anywhere; }
.server-value { overflow-wrap: anywhere; white-space: pre-wrap; }
</style>
