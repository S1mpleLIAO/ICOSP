<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'
import type { AgentMaterial } from './agentApps'
import { moment } from './dateFormat'

interface Skill extends AgentMaterial { can_delete: boolean; created_at: string }
const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const path = '/agent-materials/skills'
const scopeLabel = { private: '仅自己', shared: '平台共享' }
const skills = ref<Skill[]>([])
const scope = ref<'all' | Skill['scope']>('all')
const filters = [{ value: 'all', label: '全部' }, { value: 'private', label: '仅自己' }, { value: 'shared', label: '平台共享' }] as const
const query = ref('')
const loading = ref(false)
const loadError = ref('')
const message = ref('')
const modal = ref<'upload' | 'read' | 'remove' | null>(null)
const selected = ref<Skill>()
const file = ref<File>()
const uploadScope = ref<Skill['scope']>('private')
const body = ref('')
const error = ref('')
const busy = ref(false)
const reading = ref(false)
const visible = computed(() => skills.value.filter(skill =>
  (scope.value === 'all' || skill.scope === scope.value) && skill.name.toLowerCase().includes(query.value.trim().toLowerCase())))
const opened = computed({ get: () => modal.value !== null, set: value => { if (!value) modal.value = null } })
const title = computed(() => modal.value === 'upload' ? '上传 Skill' : modal.value === 'remove' ? '删除 Skill' : selected.value?.name || 'Skill 正文')

function report(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('ended', '登录已过期，请重新登录。')
  return e instanceof Error ? e.message : '请求失败，请重试。'
}
async function refresh() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    skills.value = (await request<{items: Skill[]}>(path, 'GET', undefined, props.token)).items
  } catch (e) { loadError.value = report(e) }
  finally { loading.value = false }
}
function startUpload() {
  file.value = undefined
  uploadScope.value = 'private'
  error.value = ''
  modal.value = 'upload'
}
function choose(event: Event) {
  const input = event.target as HTMLInputElement
  file.value = input.files?.[0]
  error.value = ''
  if (!file.value) return
  const name = file.value.name.toLowerCase()
  if (name !== 'skill.md' && !name.endsWith('.zip')) error.value = '请选择 SKILL.md 或包含 SKILL.md 的 ZIP 压缩包。'
  else if (!file.value.size || file.value.size > (name === 'skill.md' ? 65536 : 2 * 1024 * 1024))
    error.value = 'SKILL.md 须为非空文件且不超过 64 KiB，ZIP 不超过 2 MiB。'
  if (error.value) { file.value = undefined; input.value = '' }
}
async function upload() {
  if (!file.value || busy.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    const form = new FormData()
    form.set('file', file.value)
    form.set('scope', uploadScope.value)
    const created = await request<Skill>(path, 'POST', form, props.token)
    skills.value = [created, ...skills.value]
    scope.value = 'all'
    query.value = ''
    message.value = '已上传「' + created.name + '」。'
    modal.value = null
  } catch (e) { error.value = report(e) }
  finally { busy.value = false }
}
let readId = 0
async function read(skill: Skill) {
  const id = ++readId
  selected.value = skill
  modal.value = 'read'
  reading.value = true
  error.value = body.value = ''
  try {
    const detail = await request<Skill & {content: string}>(path + '/' + skill.id, 'GET', undefined, props.token)
    if (id === readId && modal.value === 'read') { body.value = detail.content; selected.value = detail }
  } catch (e) { if (id === readId && modal.value === 'read') error.value = report(e) }
  finally { if (id === readId) reading.value = false }
}
function confirmRemove(skill: Skill) {
  selected.value = skill
  error.value = ''
  modal.value = 'remove'
}
async function remove() {
  const skill = selected.value
  if (!skill || busy.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    await request(path + '/' + skill.id, 'DELETE', undefined, props.token)
    skills.value = skills.value.filter(item => item.id !== skill.id)
    message.value = '已删除「' + skill.name + '」。'
    modal.value = null
  } catch (e) { error.value = report(e); await refresh() }
  finally { busy.value = false }
}
onMounted(refresh)
</script>

<template>
  <section class="skills-panel" aria-labelledby="skill-list-title">
    <header class="skill-head"><div><h1 id="skill-list-title">Skill 目录</h1><p>上传可复用的操作说明，在 Agent 草稿中绑定使用。</p></div>
      <ElButton type="primary" :disabled="loading" @click="startUpload">上传 Skill</ElButton>
    </header>
    <div class="skill-toolbar">
      <div class="skill-filters" role="group" aria-label="筛选 Skill 范围">
        <button v-for="option in filters" :key="option.value" type="button" :aria-pressed="scope === option.value" @click="scope=option.value">{{ option.label }}</button>
      </div>
      <input v-model="query" type="search" aria-label="搜索 Skill 名称" placeholder="搜索 Skill 名称" />
    </div>
    <p v-if="loadError" class="notice negative" role="alert">{{ loadError }} <button type="button" class="text-button" @click="refresh">重新加载</button></p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="loading && !skills.length" class="directory-empty" role="status">正在加载 Skill…</p>
    <p v-else-if="!visible.length && !loadError" class="directory-empty">
      {{ query || scope !== 'all' ? '没有匹配的 Skill。' : '还没有可用的 Skill。上传后可在 Agent 草稿中绑定。' }}
    </p>
    <table v-if="visible.length" class="directory-table jobs-table skills-table">
      <caption class="sr-only">可用 Skill 列表</caption>
      <thead><tr><th scope="col">Skill 名称</th><th scope="col">可见范围</th><th scope="col">上传时间</th><th scope="col">操作</th></tr></thead>
      <tbody><tr v-for="skill in visible" :key="skill.id">
        <td data-label="Skill 名称"><div class="name-cell"><strong>{{ skill.name }}</strong><small v-if="skill.description">{{ skill.description }}</small></div></td>
        <td data-label="可见范围">{{ scopeLabel[skill.scope] }}</td>
        <td data-label="上传时间">{{ moment(skill.created_at) }}</td>
        <td data-label="操作"><div class="skill-actions">
          <button type="button" class="text-button" :aria-label="'查看正文 ' + skill.name" @click="read(skill)">查看正文</button>
          <button v-if="skill.scope === 'private' || admin" type="button" class="text-button" :disabled="!skill.can_delete"
            :title="skill.can_delete ? undefined : '请先解除 Agent 对此 Skill 的绑定'" :aria-label="'删除 ' + skill.name" @click="confirmRemove(skill)">删除</button>
        </div></td>
      </tr></tbody>
    </table>
  </section>

  <ElDialog v-model="opened" :title="title" width="min(640px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <form v-if="modal === 'upload'" id="skill-upload-form" class="skill-form" @submit.prevent="upload">
      <div class="field"><label for="skill-upload-file">Skill 文件</label>
        <input id="skill-upload-file" type="file" accept=".md,.zip" required :disabled="busy" aria-describedby="skill-format" @change="choose" />
        <small id="skill-format">支持 SKILL.md（64 KiB）或包含一个 SKILL.md 的 ZIP（2 MiB）。系统读取指令正文，忽略其他文件。</small></div>
      <div v-if="admin" class="field"><label for="skill-upload-scope">可见范围</label>
        <select id="skill-upload-scope" v-model="uploadScope" :disabled="busy">
          <option value="private">仅自己</option><option value="shared">平台共享</option></select></div>
      <p v-else class="subtle">上传后仅自己可见。</p>
    </form>
    <template v-else-if="modal === 'read' && selected">
      <p class="skill-meta">{{ selected.filename }} · {{ scopeLabel[selected.scope] }}</p>
      <p v-if="reading" class="directory-empty" role="status">正在读取正文…</p>
      <pre v-else-if="!error" class="skill-content">{{ body }}</pre>
    </template>
    <p v-else-if="modal === 'remove' && selected" class="dialog-copy">确认删除「{{ selected.name }}」？此操作无法撤销。</p>
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <template #footer>
      <ElButton :disabled="busy" @click="opened=false">{{ modal === 'read' ? '关闭' : '取消' }}</ElButton>
      <ElButton v-if="modal === 'upload'" type="primary" native-type="submit" form="skill-upload-form" :loading="busy" :disabled="!file">上传 Skill</ElButton>
      <ElButton v-if="modal === 'remove'" type="danger" :loading="busy" @click="remove">确认删除</ElButton>
    </template>
  </ElDialog>
</template>

<style scoped>
.skills-panel { min-width: 0; color: var(--ink); }
.skill-head,.skill-toolbar { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; gap: 12px; }
.skill-head h1 { margin: 0; }
.skill-head p { margin: 6px 0 0; color: var(--muted); font-size: .9rem; }
.skill-toolbar { padding: 18px 0 12px; border-bottom: 1px solid var(--line); }
.skill-filters { display: flex; flex-wrap: wrap; gap: 4px; }
.skill-filters button { padding: 8px 12px; border: 1px solid transparent; color: var(--muted); background: transparent; border-radius: 6px; }
.skill-filters button[aria-pressed=true] { color: var(--link); background: #edf5ff; border-color: var(--line); font-weight: 650; }
.skill-toolbar input,.skill-form select { min-height: 38px; border: 1px solid var(--line); border-radius: 6px; background: white; color: var(--ink); padding: 8px 10px; font: inherit; }
.skills-table .name-cell { max-width: 35rem; }
.skills-table .name-cell small { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.skill-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.skill-actions button { white-space: nowrap; }
.skill-actions button:disabled { color: var(--muted); opacity: .65; cursor: not-allowed; }
.skill-form { display: grid; gap: 18px; }
.skill-form input { max-width: 100%; }
.skill-form small,.skill-meta { color: var(--muted); line-height: 1.6; overflow-wrap: anywhere; }
.skill-content { max-height: 55vh; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; padding: 14px; border: 1px solid var(--line); border-radius: 8px; color: var(--ink); font: inherit; line-height: 1.65; }
@media (max-width: 610px) {
  .skill-toolbar input { width: 100%; }
  .skill-actions { gap: 16px; }
}
</style>
