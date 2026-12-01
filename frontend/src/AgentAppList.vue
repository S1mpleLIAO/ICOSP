<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ApiError, newKey, request } from './api'
import { appKindName, type AgentApp, type AppKind } from './agentApps'
import { moment } from './dateFormat'
import { appPath, directoryQuery } from './navigation'
import AgentSectionIcon from './AgentSectionIcon.vue'

const props = defineProps<{ token: string; kind: AppKind }>()
const emit = defineEmits<{ ended: [message: string] }>()
const rows = ref<AgentApp[]>()
const loading = ref(false)
const copying = ref('')
const error = ref('')
const copyKeys = new Map<string, string>()
const params = new URLSearchParams(location.search)
const search = ref(params.get('q') ?? '')
const sort = ref(params.get('sort') === 'name' ? 'name' : 'updated')
const ownRows = computed(() => rows.value?.filter(row => row.kind === props.kind) ?? [])
const filtered = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  const items = ownRows.value.filter(row => !term || [row.name, row.description].some(text => text.toLocaleLowerCase().includes(term)))
  return items.sort((a,b) => sort.value === 'name'
    ? a.name.localeCompare(b.name, 'zh-CN') || a.id.localeCompare(b.id)
    : Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id))
})
const title = appKindName[props.kind]
const createLabel = props.kind === 'agent' ? '新建 Agent' : '新建工作流'
const query = computed(() => directoryQuery(search.value, sort.value))
const editLink = (id: string) => '/' + appPath(props.kind, id) + query.value
watch(query, value => history.replaceState(history.state, '', location.pathname + value))
function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
  else error.value = problem.message
}
async function refresh() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try { rows.value = (await request<{ items: AgentApp[] }>('/agent-apps', 'GET', undefined, props.token)).items }
  catch (e) { report(e) }
  finally { loading.value = false }
}
async function copy(app: AgentApp) {
  if (copying.value) return
  copying.value = app.id
  error.value = ''
  const key = copyKeys.get(app.id) ?? newKey()
  copyKeys.set(app.id, key)
  try {
    const result = await request<AgentApp>('/agent-apps/' + encodeURIComponent(app.id) + '/copy', 'POST', {}, props.token, { 'Idempotency-Key': key })
    copyKeys.delete(app.id)
    location.assign(editLink(result.id))
  } catch (e) { report(e) }
  finally { copying.value = '' }
}
function restore(event: PageTransitionEvent) { if (event.persisted) void refresh() }
onMounted(() => { void refresh(); window.addEventListener('pageshow', restore) })
onBeforeUnmount(() => window.removeEventListener('pageshow', restore))
</script>
<template>
  <header class="directory-title catalog-header">
    <div><h1>{{ title }}</h1>
      <p class="lead">{{ kind === 'agent' ? '管理你的对话助手，配置模型、知识与可调用的工具。' : '创建和管理自己的工作流草稿。' }}</p>
    </div>
    <a class="el-button el-button--primary create-link" :href="editLink('new')"><span aria-hidden="true">＋</span>{{ createLabel }}</a>
  </header>
  <section class="draft-directory" :class="kind" :aria-label="title+' 草稿目录'">
    <div class="catalog-toolbar">
      <div class="catalog-count"><strong>我的草稿</strong><span v-if="rows">{{ ownRows.length }}</span></div>
      <div class="filters">
        <input v-model="search" type="search" :aria-label="'搜索'+title" placeholder="搜索名称或描述" />
        <select v-model="sort" aria-label="草稿排序"><option value="updated">最近编辑优先</option><option value="name">按名称排序</option></select>
        <button type="button" class="text-button" :disabled="loading || !!copying" @click="refresh">{{ loading ? '刷新中…' : '刷新' }}</button>
      </div>
    </div>
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <div v-if="loading && !rows" role="status" class="catalog-empty">正在加载草稿…</div>
    <div v-else-if="rows && !filtered.length" class="catalog-empty">
      <AgentSectionIcon :name="kind"/>
      <strong>{{ ownRows.length ? '没有找到匹配的草稿' : '还没有' + title + '草稿' }}</strong>
      <button v-if="ownRows.length" type="button" class="text-button" @click="search=''">清除搜索</button>
      <a v-else :href="editLink('new')">{{ createLabel }}</a>
    </div>
    <div v-else-if="filtered.length" class="draft-grid">
      <article v-for="row in filtered" :key="row.id" class="draft-card">
        <a class="draft-open" :href="editLink(row.id)" :aria-label="'编辑 ' + row.name">
          <span class="draft-icon"><AgentSectionIcon :name="kind"/></span>
          <h2>{{ row.name }}</h2>
        </a>
        <p v-if="row.description" class="draft-description">{{ row.description }}</p>
        <div v-if="kind === 'agent'" class="bindings">
          <span>{{ row.model_id ? '已选模型' : '待选模型' }}</span>
          <span v-if="row.tool_ids.length">{{ row.tool_ids.length }} 个工具</span>
          <span v-if="row.knowledge_base_ids.length">{{ row.knowledge_base_ids.length }} 个知识库</span>
          <span v-if="row.skill_ids?.length">{{ row.skill_ids.length }} 个 Skill</span>
          <span v-if="row.file_ids?.length">{{ row.file_ids.length }} 份文件</span>
        </div>
        <div class="draft-footer"><time :datetime="row.updated_at">编辑于 {{ moment(row.updated_at) }}</time>
          <button class="text-button" type="button" :disabled="!!copying" :aria-label="'复制 '+row.name" @click="copy(row)">{{ copying === row.id ? '复制中…' : '复制' }}</button>
        </div>
      </article>
    </div>
  </section>
</template>
<style scoped>
.catalog-header .lead { margin-top: 6px; }
.create-link { text-decoration: none; gap: 5px; }
.create-link span { font-size: 1.1rem; }
.draft-directory { --tile-bg: #e9e5ff; --tile-color: #5840a9; min-width: 0; }
.workflow { --tile-bg: #d7f1ed; --tile-color: #167264; }
.catalog-toolbar,.filters,.catalog-count,.draft-footer,.bindings { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.catalog-toolbar { padding: 14px 0; border-top: 1px solid var(--line); justify-content: space-between; margin-bottom: 4px; }
.catalog-count strong { font-size: 1rem; }
.catalog-count span { border-radius: 5px; padding: 2px 7px; background: #dce7f3; font-size: .78rem; color: var(--muted); }
.filters { display: grid; grid-template-columns: minmax(9rem,15rem) auto auto; margin-left: auto; }
.filters input,.filters select { font: inherit; font-size: .85rem; color: var(--ink); border: 1px solid var(--line); border-radius: 8px; background: #fff; min-height: 37px; min-width: 0; padding: 7px 9px; }
.filters input { width: min(100%,15rem); }
.draft-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(min(100%,270px),1fr)); gap: 14px; }
.draft-card { min-width: 0; display: flex; flex-direction: column; gap: 13px; padding: 17px; border: 1px solid var(--line); border-radius: 13px; background: #ffffffed; box-shadow: 0 3px 10px #263c5410; }
.draft-open { display: flex; align-items: center; gap: 12px; color: var(--ink); text-decoration: none; }
.draft-open:hover { color: var(--link); }
.draft-open h2 { margin: 0; font-size: 1.03rem; line-height: 1.45; overflow-wrap: anywhere; }
.draft-icon,.catalog-empty > svg { color: var(--tile-color); background: var(--tile-bg); border-radius: 10px; }
.draft-icon { display: grid; place-items: center; width: 41px; height: 41px; flex: none; }
.draft-icon svg { width: 24px; height: 24px; }
.draft-description { color: var(--muted); font-size: .88rem; line-height: 1.55; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
.bindings span { color: var(--muted); background: #f1f5fa; font-size: .75rem; border-radius: 4px; padding: 3px 6px; }
.draft-footer { justify-content: space-between; margin-top: auto; padding-top: 9px; border-top: 1px solid var(--line); font-size: .75rem; color: var(--muted); }
.catalog-empty { display: grid; place-items: center; align-content: center; min-height: 220px; gap: 12px; background: #ffffffbd; border: 1px dashed var(--line); border-radius: 13px; color: var(--muted); }
.catalog-empty > svg { width: 46px; height: 46px; padding: 10px; }
.catalog-empty a { font-size: .87rem; }
@media(max-width:640px) {
  .filters { width: 100%; grid-template-columns: minmax(0,1fr) auto auto; }
  .filters input { width: 100%; }
}
</style>
