<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ElButton, ElDialog, ElSelect, ElOption } from 'element-plus'
import { ApiError, newKey, request } from './api'
import { appKindName, type AgentApp, type AgentConfig, type AgentModel, type AgentTool, type AppKind } from './agentApps'
import { basesPath, type KnowledgeBase } from './knowledge'
import { moment } from './dateFormat'
import Field from './Field.vue'
import AgentChatPreview from './AgentChatPreview.vue'
import AgentToolPicker from './AgentToolPicker.vue'
import AgentMaterialBinding from './AgentMaterialBinding.vue'
import { appDirectory, appPath, directoryQuery, modelsPage } from './navigation'

const WorkflowStudio = defineAsyncComponent(() => import('./WorkflowStudio.vue'))
const props = defineProps<{ appId?: string; routeKind: AppKind; token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const app = ref<AgentApp>()
const kind = ref<AppKind>(props.routeKind)
const sections = { basic: '基本信息', instructions: '模型与指令', capabilities: '工具与知识', materials: 'Skills 与文件' } as const
const section = ref<keyof typeof sections>(props.appId && props.routeKind === 'agent' ? 'instructions' : 'basic')
function goToPreview() {
  document.getElementById('preview-title')?.focus()
}
const skillWork = ref(false)
const fileWork = ref(false)
const materialWork = computed(() => skillWork.value || fileWork.value)
const studio = ref<InstanceType<typeof WorkflowStudio>>()
const params = new URLSearchParams(location.search)
const showStudio = computed(() => app.value?.kind === 'workflow' && params.get('view') !== 'settings')
const workflowSettings = computed(() => {
  const query = new URLSearchParams(returnQuery)
  query.set('view', 'settings')
  return location.pathname + '?' + query.toString()
})
const returnQuery = directoryQuery(params.get('q'), params.get('sort'))
const directoryUrl = computed(() => '/' + appDirectory(kind.value) + returnQuery)
type Draft = AgentConfig & { name: string; description: string }
function fields(value?: AgentApp): Draft {
  return {
    name: value?.name ?? '', description: value?.description ?? '', instructions: value?.instructions ?? '',
    model_id: value?.model_id ?? null, tool_ids: [...(value?.tool_ids ?? [])],
    knowledge_base_ids: [...(value?.knowledge_base_ids ?? [])],
    skill_ids: [...(value?.skill_ids ?? [])], file_ids: [...(value?.file_ids ?? [])],
  }
}
const draft = ref<Draft>(fields())
function sameSelection(left: string[], right: string[]) {
  return JSON.stringify([...left].sort()) === JSON.stringify([...right].sort())
}
const changes = computed(() => {
  const previous = fields(app.value)
  const current = draft.value
  const changed: Partial<Draft> = {}
  if (current.name !== previous.name) changed.name = current.name
  if (current.description !== previous.description) changed.description = current.description
  if (kind.value === 'agent') {
    if (current.model_id !== previous.model_id) changed.model_id = current.model_id
    if (current.instructions !== previous.instructions) changed.instructions = current.instructions
    for (const key of ['tool_ids', 'knowledge_base_ids', 'skill_ids', 'file_ids'] as const) {
      if (!sameSelection(current[key], previous[key])) changed[key] = current[key]
    }
  }
  return changed
})
const dirty = computed(() => Object.keys(changes.value).length > 0 || materialWork.value)

function catalog<T>(url: string) {
  const items = shallowRef<T[]>()
  const loading = ref(false)
  const error = ref('')
  async function load() {
    if (loading.value) return
    loading.value = true
    error.value = ''
    try { items.value = (await request<{ items: T[] }>(url, 'GET', undefined, props.token)).items }
    catch (e) {
      if ((e as ApiError).status === 401) emit('ended', '登录已过期，请重新登录。')
      else error.value = (e as ApiError).message
    } finally { loading.value = false }
  }
  return { items, loading, error, load }
}
const { items: bases, loading: loadingBases, error: catalogError, load: loadBases } = catalog<KnowledgeBase>(basesPath)
const { items: modelCatalog, loading: loadingModels, error: modelError, load: loadModels } = catalog<AgentModel>('/models')
const { items: tools, loading: loadingTools, error: toolError, load: loadTools } = catalog<AgentTool>('/agent-apps/tools')
const models = computed(() => modelCatalog.value?.filter(model => model.kind === 'llm' && model.enabled !== false) ?? [])
const missingModel = computed(() => !draft.value.model_id || (!!modelCatalog.value && !models.value.some(model => model.id === draft.value.model_id)))
const previewBlock = computed(() => {
  if (conflict.value) return '载入最新版本后可继续预览。'
  if (busy.value) return '正在处理草稿…'
  if (missingModel.value) return draft.value.model_id ? '所选模型已不可用，请更换模型。' : '选择并保存大语言模型后可预览。'
  if (!app.value || dirty.value) return '保存草稿后可预览当前配置。'
  return ''
})
const busy = ref(false)
const missing = ref(false)
const conflict = ref(false)
const reviewed = ref(false)
const feedback = ref('')
const error = ref('')
const nameError = ref('')
const descriptionError = ref('')
const instructionsError = ref('')
const confirmLeave = ref(false)
let pendingLeave: (() => void) | undefined
let creation: { payload: string; key: string } | undefined
const path = '/agent-apps' + (props.appId ? '/' + encodeURIComponent(props.appId) : '')

function fill(value: AgentApp) {
  app.value = value
  kind.value = value.kind
  draft.value = fields(value)
}
function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
  else if (problem.status === 404 || problem.status === 403) {
    missing.value = true
    error.value = '找不到此应用，或当前账户无权访问。'
  } else error.value = problem.message
}
function reportConflict() {
  conflict.value = true
  error.value = '此草稿已在其他页面更新，请载入最新版本后核对修改。'
}
async function load(keepDraft = false) {
  if (busy.value || !props.appId) return
  busy.value = true
  error.value = ''
  const edits = changes.value
  try {
    const latest = await request<AgentApp>(path, 'GET', undefined, props.token)
    if (latest.kind !== props.routeKind) {
      location.replace('/' + appPath(latest.kind, latest.id) + returnQuery)
      return
    }
    fill(latest)
    if (keepDraft) {
      Object.assign(draft.value, edits)
      reviewed.value = Object.keys(changes.value).length > 0
      feedback.value = reviewed.value ? '已载入最新版本并保留你的修改，请核对后保存。' : '已载入最新版本。'
    }
    conflict.value = false
  } catch (e) { report(e) }
  finally { busy.value = false }
}
async function save() {
  if (busy.value || conflict.value || missing.value || materialWork.value) return
  feedback.value = error.value = ''
  const title = draft.value.name.trim()
  nameError.value = !title ? '请输入应用名称。' : [...title].length > 80 ? '应用名称最多可输入 80 个字符。' : ''
  descriptionError.value = [...draft.value.description].length > 1000 ? '应用描述最多可输入 1000 个字符。' : ''
  instructionsError.value = kind.value === 'agent' && [...draft.value.instructions].length > 16000 ? '指令最多可输入 16000 个字符。' : ''
  if (nameError.value || descriptionError.value || instructionsError.value) {
    section.value = nameError.value || descriptionError.value ? 'basic' : 'instructions'
    await nextTick()
    document.getElementById(nameError.value ? 'app-name' : descriptionError.value ? 'app-description' : 'agent-instructions')?.focus()
    return
  }
  busy.value = true
  try {
    const body = { ...changes.value, name: title }
    if (app.value) {
      fill(await request<AgentApp>(path, 'PATCH', { ...body, revision: app.value.revision }, props.token))
      reviewed.value = false
      feedback.value = '草稿已保存。'
    } else {
      const data = { ...body, kind: kind.value, description: draft.value.description }
      const payload = JSON.stringify(data)
      if (creation?.payload !== payload) creation = { payload, key: newKey() }
      const created = await request<AgentApp>(path, 'POST', data, props.token, { 'Idempotency-Key': creation.key })
      fill(created)
      location.replace('/' + appPath(created.kind, created.id) + returnQuery)
    }
  } catch (e) {
    if (app.value && (e as ApiError).code === 'DRAFT_REVISION_CONFLICT') reportConflict()
    else report(e)
  } finally { busy.value = false }
}
function beforeLeave(proceed: () => void) {
  if (studio.value) { studio.value.beforeLeave(proceed); return }
  if (busy.value && dirty.value) return
  if (!dirty.value) { proceed(); return }
  pendingLeave = proceed
  confirmLeave.value = true
}
function discard() {
  if (app.value) fill(app.value)
  else draft.value = fields()
  skillWork.value = fileWork.value = false
  confirmLeave.value = false
  const proceed = pendingLeave
  pendingLeave = undefined
  proceed?.()
}
function guardUnload(event: BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = '' }
}
watch(() => kind.value === 'agent' && (!!app.value || !props.appId), active => {
  if (active) {
    if (!bases.value) void loadBases()
    if (!modelCatalog.value) void loadModels()
    if (!tools.value) void loadTools()
  }
}, { immediate: true })
watch(changes, () => { if (dirty.value && !reviewed.value) feedback.value = '' })
defineExpose({ beforeLeave, isDirty: () => dirty.value || !!studio.value?.isDirty() })
onMounted(() => { if (props.appId) void load(); window.addEventListener('beforeunload', guardUnload) })
onBeforeUnmount(() => window.removeEventListener('beforeunload', guardUnload))
</script>
<template>
  <template v-if="showStudio && app">
    <nav class="workflow-links" aria-label="工作流导航"><a :href="directoryUrl">返回工作流目录</a><a :href="workflowSettings">基本信息</a></nav>
    <WorkflowStudio ref="studio" :app-id="app.id" :token="token" :name="app.name" @ended="emit('ended',$event)"/>
  </template>
  <template v-else>
  <header class="directory-title">
    <div><a class="back-link" :href="directoryUrl">{{ kind === 'agent' ? '返回 Agent 目录' : '返回工作流目录' }}</a>
      <h1>{{ app?.name || ((appId ? '编辑' : '新建') + (kind === 'agent' ? ' Agent' : '工作流')) }}</h1>
      <p v-if="app" class="lead">{{ appKindName[app.kind] }} · 私有草稿 · 最近编辑 <time :datetime="app.updated_at">{{ moment(app.updated_at) }}</time></p>
      <p v-else-if="!appId" class="lead">{{ kind === 'agent' ? '配置对话行为与可用资源，保存后即可预览。' : '填写名称后，即可进入画布添加节点和测试工作流。' }}</p>
    </div>
    <div v-if="(app || !appId) && !missing" class="app-save">
      <a v-if="kind === 'workflow' && app" class="text-button" :href="'/' + appPath('workflow', app.id) + returnQuery">打开编排</a>
      <span v-if="feedback" role="status">{{ feedback }}</span>
      <span v-else-if="materialWork" class="subtle" role="status">正在准备绑定的素材…</span>
      <span v-else-if="dirty" class="subtle">有未保存的修改</span>
      <button v-if="kind === 'agent'" class="text-button narrow-preview" type="button" @click="goToPreview">对话预览</button>
      <ElButton form="agent-config" native-type="submit" type="primary" :loading="busy" :disabled="conflict || materialWork || (!!app && !dirty)">{{ kind === 'workflow' && !appId ? '创建并进入编排' : '保存草稿' }}</ElButton>
    </div>
  </header>
  <p v-if="error" class="notice negative" role="alert">{{ error }}
    <button v-if="conflict" type="button" class="text-button" :disabled="busy" @click="load(true)">载入最新版本</button>
    <button v-else-if="appId && !app && !missing" type="button" class="text-button" :disabled="busy" @click="load()">重新加载</button>
  </p>
  <p v-if="appId && !app && busy" class="directory-empty" role="status">正在加载应用草稿…</p>
  <div v-if="(app || !appId) && !missing" class="editor-layout" :class="{ 'with-preview': kind === 'agent' }">
    <form id="agent-config" class="details-card compute-card app-form" novalidate @submit.prevent="save"
      @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
      <nav v-if="kind === 'agent'" class="config-nav" aria-label="Agent 配置分区">
        <button v-for="(label, key) in sections" :key="key" type="button" :aria-pressed="section === key" :aria-controls="'agent-section-'+key" @click="section=key">{{ label }}</button>
      </nav>
      <section id="agent-section-basic" v-show="section === 'basic'" class="form-section" aria-labelledby="basic-heading">
        <h2 id="basic-heading" :class="{ 'sr-only': kind === 'agent' }">基本信息</h2>
        <div><Field v-model="draft.name" name="app-name" label="应用名称" autocomplete="off" required :disabled="busy" :error="nameError" @update:model-value="nameError=''"/>
          <small v-if="reviewed && 'name' in changes" class="server-value">服务器当前名称：{{ app?.name }}</small>
        </div>
        <div class="field"><label for="app-description">应用描述（选填）</label>
          <textarea id="app-description" v-model="draft.description" rows="2" :disabled="busy" :aria-invalid="!!descriptionError" aria-describedby="app-description-hint" @input="descriptionError=''"></textarea>
          <small id="app-description-hint" :class="{ 'field-error': descriptionError }">{{ descriptionError || '最多 1000 个字符' }}</small>
          <small v-if="reviewed && 'description' in changes" class="server-value">服务器当前描述：{{ app?.description || '未填写' }}</small>
        </div>
      </section>
      <template v-if="kind === 'agent'">
        <section id="agent-section-instructions" v-show="section === 'instructions'" class="form-section" aria-labelledby="agent-config-heading">
          <h2 id="agent-config-heading" class="sr-only">模型与指令</h2>
          <div class="field dialog-fields"><label for="agent-model">大语言模型</label>
            <select id="agent-model" v-model="draft.model_id" :disabled="busy || loadingModels || !!modelError">
              <option :value="null">{{ loadingModels ? '正在加载模型…' : '选择大语言模型' }}</option>
              <option v-if="draft.model_id && !models.some(m => m.id === draft.model_id)" :value="draft.model_id" disabled>{{ loadingModels || modelError ? '已绑定的模型' : '已绑定的模型不可用' }}</option>
              <option v-for="model in models" :key="model.id" :value="model.id">{{ model.name }} · {{ model.scope === 'shared' ? '平台共享' : '仅自己' }}</option>
            </select>
            <small v-if="modelError" role="alert">{{ modelError }} <button type="button" class="text-button" @click="loadModels">重新加载</button></small>
            <small v-else-if="!loadingModels && !models.length">当前账户暂无可用的大语言模型。<a :href="'/' + modelsPage">前往模型管理</a></small>
            <small v-if="reviewed && 'model_id' in changes" class="server-value">服务器当前模型：{{ models.find(m => m.id === app?.model_id)?.name || app?.model_id || '未选择' }}</small>
          </div>
          <div class="field"><label for="agent-instructions">Agent 指令</label>
            <textarea id="agent-instructions" v-model="draft.instructions" rows="5" :disabled="busy"
              placeholder="描述 Agent 的职责、何时使用工具以及回答要求…" :aria-invalid="!!instructionsError" aria-describedby="instructions-hint" @input="instructionsError=''"></textarea>
            <small id="instructions-hint" :class="{ 'field-error': instructionsError }">{{ instructionsError || '每轮对话都会使用这些指令。' }}</small>
            <small v-if="reviewed && 'instructions' in changes" class="server-value">服务器当前指令：{{ app?.instructions || '未填写' }}</small>
          </div>
        </section>
        <section id="agent-section-capabilities" v-show="section === 'capabilities'" class="form-section" aria-labelledby="capabilities-heading">
          <h2 id="capabilities-heading" class="sr-only">工具与知识</h2>
          <div class="field"><span class="field-heading">可调用工具</span>
            <small v-if="loadingTools" role="status">正在加载工具…</small>
            <small v-else-if="toolError" role="alert">{{ toolError }} <button type="button" class="text-button" @click="loadTools">重新加载</button></small>
            <AgentToolPicker v-else v-model="draft.tool_ids" :tools="tools ?? []" :disabled="busy"/>
            <small v-if="draft.tool_ids.length">已启用：{{ draft.tool_ids.map(id => tools?.find(tool => tool.id === id)?.name ?? id).join('、') }}</small>
            <small v-if="reviewed && 'tool_ids' in changes" class="server-value">服务器当前工具：{{ app?.tool_ids.map(id => tools?.find(tool => tool.id === id)?.name ?? id).join('、') || '未选择' }}</small>
          </div>
          <div class="field"><label for="agent-knowledge">知识检索 · 由 Agent 决定</label>
            <ElSelect id="agent-knowledge" v-model="draft.knowledge_base_ids" multiple filterable clearable
              :disabled="busy || loadingBases || !!catalogError" :loading="loadingBases"
              placeholder="搜索并选择知识库" no-data-text="还没有知识库" no-match-text="没有匹配的知识库">
              <ElOption v-for="base in bases" :key="base.id" :value="base.id" :label="base.name">
                {{ base.name }} · {{ base.document_count }} 份文档
              </ElOption>
            </ElSelect>
            <small>已选 {{ draft.knowledge_base_ids.length }} 个库。Agent 可按问题检索这些库中已完成索引的文档。</small>
            <small v-if="catalogError" role="alert">{{ catalogError }} <button type="button" class="text-button" @click="loadBases">重新加载</button></small>
            <small v-if="reviewed && 'knowledge_base_ids' in changes" class="server-value">服务器当前选择：{{ app?.knowledge_base_ids.map(id => bases?.find(base => base.id === id)?.name ?? id).join('、') || '未选择' }}</small>
          </div>
        </section>
        <section id="agent-section-materials" v-show="section === 'materials'" class="form-section" aria-labelledby="materials-heading">
          <h2 id="materials-heading" class="sr-only">Skills 与文件</h2>
          <AgentMaterialBinding v-model="draft.skill_ids" kind="skills" :token="token" :disabled="busy"
            :server-ids="reviewed && 'skill_ids' in changes ? app?.skill_ids : undefined"
            @working="skillWork=$event" @ended="emit('ended',$event)" />
          <AgentMaterialBinding v-model="draft.file_ids" kind="files" :token="token" :disabled="busy"
            :server-ids="reviewed && 'file_ids' in changes ? app?.file_ids : undefined"
            @working="fileWork=$event" @ended="emit('ended',$event)" />
        </section>
      </template>
    </form>
    <AgentChatPreview v-if="kind === 'agent'" :key="app?.id + '-' + app?.revision" :app="app" :token="token" :tools="tools ?? []"
      :blocked="previewBlock" :missing-model="missingModel" @ended="emit('ended', $event)" @conflict="reportConflict"/>
  </div>
  <ElDialog v-model="confirmLeave" title="放弃未保存的修改？" width="min(420px, 92vw)" align-center :close-on-click-modal="false">
    离开后，本次尚未保存的应用修改将丢失。
    <template #footer>
      <ElButton autofocus @click="confirmLeave=false">继续编辑</ElButton>
      <ElButton @click="discard">放弃修改并离开</ElButton>
    </template>
  </ElDialog>
  </template>
</template>
<style scoped>
.workflow-links {display:flex;gap:16px;justify-content:space-between;align-items:center;margin-bottom:8px}
.workflow-links a {font-size:.86rem;color:var(--link);text-decoration:none}
.workflow-links a:hover {text-decoration:underline}
.editor-layout { display: grid; gap: 16px; align-items: start; container-type: inline-size; }
.with-preview { grid-template-columns: minmax(0, 1.06fr) minmax(0, 1fr); }
.app-form,.form-section { display: grid; gap: 14px; min-width: 0; }
.config-nav { display: flex; gap: 3px; flex-wrap: wrap; padding: 4px; background: #edf2f8; border-radius: 8px; }
.config-nav button { flex: 1 1 auto; min-height: 34px; font-size: .79rem; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--muted); padding: 4px 6px; }
.config-nav button[aria-pressed=true] { background: white; color: var(--ink); border-color: var(--line); box-shadow: 0 1px 3px #3048651a; font-weight: 650; }
.form-section { padding-top: 3px; }
.narrow-preview { display: none; }
@media(max-width:1000px) { .narrow-preview { display: inline-block; } }
@media(max-width:480px) { .config-nav { display: grid; grid-template-columns: 1fr 1fr; } }
.app-form .dialog-fields { gap: 6px; }
.app-form textarea { width: 100%; min-width: 0; resize: vertical; border: 1px solid var(--line); border-radius: 8px; padding: 9px 12px; font: inherit; line-height: 1.6; color: var(--ink); background: white; }
.field-heading { font-size: .9rem; font-weight: 600; color: var(--ink); }
.app-save { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; overflow-wrap: anywhere; font-size: .86rem; }
.server-value { overflow-wrap: anywhere; white-space: pre-wrap; }
@container (min-width: 720px) { .with-preview > :last-child { position: sticky; top: 16px; } }
@container (max-width: 719px) { .with-preview > * { grid-column: 1 / -1; } }
</style>
