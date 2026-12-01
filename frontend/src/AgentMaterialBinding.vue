<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ApiError, request } from './api'
import type { AgentMaterial } from './agentApps'

const props = defineProps<{ kind: 'skills' | 'files'; token: string; disabled: boolean; serverIds?: string[] }>()
const selected = defineModel<string[]>({ required: true })
const emit = defineEmits<{ ended: [message: string]; working: [value: boolean] }>()
const isSkill = props.kind === 'skills'
const label = isSkill ? 'Skill' : '文件'
const chooseLabel = isSkill ? '选择已有 Skill' : '选择已有文件'
const uploadLabel = isSkill ? '上传 Skill' : '上传文件'
const path = '/agent-materials/' + props.kind
const list = ref<AgentMaterial[]>([])
const loading = ref(false)
const uploading = ref(false)
const pending = ref<string[]>([])
const expanded = ref(false)
const search = ref('')
const loadError = ref('')
const actionError = ref('')
const uploadInput = ref<HTMLInputElement>()
let timer: ReturnType<typeof setTimeout> | undefined
let active = true
const limit = 16
const available = computed(() => {
  const q = search.value.trim().toLowerCase()
  return list.value.filter(item => !selected.value.includes(item.id) && !pending.value.includes(item.id)
    && (!q || [item.name, item.filename, item.description].some(value => value?.toLowerCase().includes(q))))
})
const work = computed(() => uploading.value || pending.value.length > 0)
function chooseExisting(item: AgentMaterial) {
  if (item.status === 'ready') bind(item.id)
  else { pending.value = [...pending.value, item.id]; schedule() }
}
function toggleCatalog() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
}
watch(work, value => emit('working', value), { flush: 'sync' })
function name(id: string) { return list.value.find(item => item.id === id)?.name ?? id }
function bind(id: string) {
  if (!selected.value.includes(id) && selected.value.length < limit) selected.value = [...selected.value, id]
}
function upsert(item: AgentMaterial) {
  list.value = [item, ...list.value.filter(row => row.id !== item.id)]
}
function failed(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
  return problem.message
}
function schedule() {
  clearTimeout(timer)
  if (active && pending.value.length) timer = setTimeout(refreshPending, 2200)
}
async function refreshPending() {
  const ids = [...pending.value]
  if (!ids.length) return
  try {
    const data = await request<{ items: AgentMaterial[] }>(path, 'GET', undefined, props.token)
    if (!active) return
    for (const id of ids) {
      if (!pending.value.includes(id)) continue
      const item = data.items.find(row => row.id === id)
      if (item) upsert(item)
      if (item && item.status !== 'ready' && item.status !== 'failed') continue
      pending.value = pending.value.filter(value => value !== id)
      if (item?.status === 'ready') bind(id)
      else actionError.value = item ? item.name + ' 解析失败。' + (item.error || '') : '待绑定的文件已移除。'
    }
  } catch (e) {
    if (!active) return
    actionError.value = failed(e)
    pending.value = pending.value.filter(id => !ids.includes(id))
  }
  schedule()
}
async function load() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<{ items: AgentMaterial[] }>(path, 'GET', undefined, props.token)
    if (active) list.value = data.items
  } catch (e) { if (active) loadError.value = failed(e) }
  finally { loading.value = false }
}
async function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || uploading.value || props.disabled) return
  actionError.value = ''
  if (selected.value.length + pending.value.length >= limit) { actionError.value = isSkill ? '每个 Agent 最多可绑定 16 个 Skill。' : '每个 Agent 最多可绑定 16 份文件。'; return }
  uploading.value = true
  try {
    const form = new FormData()
    form.set('file', file)
    const item = await request<AgentMaterial>(path, 'POST', form, props.token)
    if (!active) return
    upsert(item)
    if (item.status === 'ready') bind(item.id)
    else if (item.status === 'failed') actionError.value = item.error || '文件解析失败。'
    else { pending.value = [...pending.value, item.id]; schedule() }
  } catch (e) { if (active) actionError.value = failed(e) }
  finally { uploading.value = false }
}
async function retry(item: AgentMaterial) {
  if (uploading.value || props.disabled || selected.value.length + pending.value.length >= limit) return
  uploading.value = true
  actionError.value = ''
  try {
    const result = await request<AgentMaterial>(path + '/' + encodeURIComponent(item.id) + '/retry', 'POST', {}, props.token)
    if (!active) return
    upsert(result)
    if (result.status === 'ready') bind(item.id)
    else { pending.value = [...pending.value, item.id]; schedule() }
  } catch (e) { if (active) actionError.value = failed(e) }
  finally { uploading.value = false }
}
onMounted(load)
onBeforeUnmount(() => { active = false; clearTimeout(timer) })
</script>
<template>
  <div class="material-field">
    <div class="material-heading"><h3>{{ isSkill ? 'Skills' : '参考文件' }}</h3><small>已绑定 {{ selected.length }} / 16</small></div>
    <p class="material-hint">{{ isSkill ? '绑定可复用的操作说明，供 Agent 按问题读取。' : '为当前 Agent 提供可在对话中查阅的文档。' }}</p>
    <ul v-if="selected.length || pending.length" class="selected-items">
      <li v-for="id in selected" :key="id"><span>{{ name(id) }}</span>
        <button type="button" class="text-button" :disabled="disabled" :aria-label="'解绑 '+name(id)" @click="selected=selected.filter(value => value !== id)">解绑</button></li>
      <li v-for="id in pending" :key="id"><span>{{ name(id) }} · 等待解析</span>
        <button type="button" class="text-button" @click="pending=pending.filter(value => value !== id)">取消等待</button></li>
    </ul>
    <div class="material-actions">
      <button type="button" class="material-action" :disabled="disabled || loading || uploading" :aria-expanded="expanded" @click="toggleCatalog">{{ expanded ? '收起列表' : chooseLabel }}</button>
      <button type="button" class="material-action" :disabled="disabled || uploading || loading || selected.length + pending.length >= limit" @click="uploadInput?.click()">{{ uploading ? '正在上传…' : uploadLabel }}</button>
      <input ref="uploadInput" type="file" hidden :accept="isSkill ? '.md,.zip' : '.pdf,.docx,.txt,.md'" :aria-label="uploadLabel" @change="chooseFile">
    </div>
    <small class="material-hint">{{ isSkill ? '支持 SKILL.md（64 KiB）及含 SKILL.md 的 ZIP（2 MiB）。' : '支持 PDF、DOCX、TXT、MD，每个文件最多 20 MiB。' }}</small>
    <p v-if="loadError" class="material-error" role="alert">{{ loadError }} <button type="button" class="text-button" @click="load">重新加载</button></p>
    <p v-if="actionError" class="material-error" role="alert">{{ actionError }}</p>
    <div v-if="expanded" class="material-catalog">
      <input v-model="search" type="search" :aria-label="'搜索已有' + (isSkill ? ' Skill' : label)" :placeholder="'搜索已有' + (isSkill ? ' Skill' : label)" @keydown.enter.prevent />
      <p v-if="loading" class="material-hint" role="status">正在加载…</p>
      <p v-else-if="!available.length" class="material-hint">{{ search ? '没有匹配项。' : '暂无更多可绑定项。' }}</p>
      <ul v-else>
        <li v-for="item in available" :key="item.id">
          <div><strong>{{ item.name }}</strong><small>{{ isSkill ? (item.scope === 'shared' ? '平台共享' : '仅自己') : item.filename }}
            <template v-if="item.status === 'failed'"> · {{ item.error || '解析失败' }}</template>
            <template v-else-if="item.status !== 'ready'"> · 正在解析</template>
          </small><small v-if="item.description">{{ item.description }}</small></div>
          <button v-if="item.status === 'failed' && !isSkill" type="button" class="text-button" :disabled="disabled || uploading || selected.length + pending.length >= limit" @click="retry(item)">重试并绑定</button>
          <button v-else type="button" class="text-button" :aria-label="'绑定 '+item.name" :disabled="disabled || uploading || selected.length + pending.length >= limit"
            @click="chooseExisting(item)">{{ item.status === 'ready' ? '绑定' : '解析后绑定' }}</button>
        </li>
      </ul>
    </div>
    <small v-if="serverIds" class="server-value">服务器当前绑定：{{ serverIds.map(name).join('、') || '未选择' }}</small>
  </div>
</template>
<style scoped>
.material-field { display: grid; gap: 7px; min-width: 0; }
.material-heading,.material-actions,.selected-items li,.material-catalog li { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.material-heading h3 { margin: 0; font-size: .91rem; }
.material-heading small,.material-hint,.material-catalog small { color: var(--muted); font-size: .79rem; line-height: 1.55; }
.material-actions { justify-content: flex-start; flex-wrap: wrap; }
.material-action { background: #fff; color: var(--link); border: 1px solid var(--line); border-radius: 6px; padding: 6px 11px; font-size: .83rem; }
.material-action:disabled,.text-button:disabled { opacity: .55; }
.material-field ul { list-style: none; margin: 0; padding: 0; }
.selected-items li { background: #f1f5fb; border-radius: 6px; margin: 3px 0; padding: 4px 9px; font-size: .83rem; }
.material-field li span,.material-catalog li div { overflow-wrap: anywhere; min-width: 0; }
.material-field li button { flex: none; font-size: .78rem; }
.material-error { color: #99332d; font-size: .83rem; }
.material-catalog { padding: 10px; border: 1px solid var(--line); border-radius: 8px; background: #fff; }
.material-catalog input { width: 100%; border: 1px solid var(--line); border-radius: 6px; padding: 7px 9px; font-size: .84rem; margin-bottom: 6px; }
.material-catalog ul { max-height: 17rem; overflow: auto; }
.material-catalog li { padding: 7px 1px; border-bottom: 1px solid var(--line); }
.material-catalog strong { font-size: .85rem; } .material-catalog small { display: block; }
</style>
