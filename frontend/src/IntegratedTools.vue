<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'

import ToolTrial, { type TrialTool } from './ToolTrial.vue'
import { integrationsHome } from './navigation'

interface Connected { id:string; name:string; description:string; group:string; scope:Scope; input_schema:Record<string,unknown> }
const toolHome = '/' + integrationsHome + '/tools'
const choices = [
  {tab:'mcp', title:'连接 MCP 服务', detail:'填写 HTTP 端点与凭据，自动发现服务提供的工具。'},
  {tab:'openapi', title:'导入 OpenAPI', detail:'从 OpenAPI 3 规范生成可调用的查询操作。'},
  {tab:'workflows', title:'发布工作流工具', detail:'将已保存的编排发布为可复用的工具版本。'},
]
function connectedTab(id:string) {
  return id.startsWith('mcp_') ? 'mcp' : id.startsWith('wf_') ? 'workflows' : 'openapi'
}
type Scalar = string | number | boolean
type Scope = 'personal' | 'shared'
type Filter = Scope | 'all' | 'source'
interface Parameter {
  type: 'string' | 'integer' | 'number' | 'boolean'
  description?: string
  enum?: Scalar[]
  default?: Scalar
  minimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
}
interface Source {
  id: string
  name: string
  group: string
  description: string
  parameters: { properties: Record<string, Parameter>; required?: string[] }
}
interface Config {
  id: string
  name: string
  scope: Scope
  source_id: string
  description: string
  fixed_args: Record<string, Scalar>
  revision: number
  can_manage: boolean
}
interface Row {
  id: string
  name: string
  description: string
  scope: Scope | 'source'
  source?: Source
  config?: Config
  connection?: Connected
}
const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const scopes = { personal: '仅自己', shared: '平台共享', source: '工具来源' }
const filters: { id: Filter; label: string }[] = [
  { id: 'all', label: '全部' }, { id: 'personal', label: '我的工具' },
  { id: 'shared', label: '共享工具' }, { id: 'source', label: '工具来源' },
]
const sources = ref<Source[]>([])
const configs = ref<Config[]>([])
const connected = ref<Connected[]>([])
const choosing = ref(false)
const trial = ref<TrialTool>()
const sharedAllowed = ref(false)
const loading = ref(false)
const saving = ref(false)
const search = ref('')
const filter = ref<Filter>('all')
const loadError = ref('')
const feedback = ref('')
const formError = ref('')
const editing = ref(false)
const original = ref<Config>()
const removal = ref<Config>()
const confirming = ref(false)
const form = ref({ name: '', description: '', source_id: '', scope: 'personal' as Scope, fixed: {} as Record<string, Scalar> })
const fixedKeys = computed(() => new Set(Object.keys(form.value.fixed)))
const selected = computed(() => sources.value.find(item => item.id === form.value.source_id))
const rows = computed<Row[]>(() => {
  const base = new Map(sources.value.map(s => [s.id, s]))
  return [
    ...configs.value.map(config => ({ id: config.id, name: config.name, scope: config.scope, config,
      source: base.get(config.source_id), description: config.description || base.get(config.source_id)?.description || '' })),
    ...connected.value.map(connection => ({ id:connection.id, name:connection.name, scope:connection.scope, description:connection.description, connection })),
    ...sources.value.map(source => ({ id: source.id, name: source.name, scope: 'source' as const,
      source, description: source.description })),
  ]
})
const matches = computed(() => {
  const term = search.value.trim().toLowerCase()
  return rows.value.filter(row => (filter.value === 'all' || filter.value === row.scope)
    && [row.name, row.description, row.id, row.connection?.group, row.source?.name, row.source?.group].some(value => value?.toLowerCase().includes(term)))
})
let loadSequence = 0
function report(error: unknown) {
  if (error instanceof ApiError && error.status === 401) emit('ended', '登录已过期，请重新登录。')
  return error instanceof Error ? error.message : '操作失败，请重试。'
}
async function refresh() {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  try {
    const [available, managed] = await Promise.all([
      request<{items: Source[]}>('/agent-tools/sources', 'GET', undefined, props.token),
      request<{items: Config[]; connected: Connected[]; can_manage_shared: boolean}>('/agent-tools', 'GET', undefined, props.token),
    ])
    if (sequence !== loadSequence) return
    sources.value = available.items
    configs.value = managed.items
    connected.value = managed.connected
    sharedAllowed.value = managed.can_manage_shared
  } catch (error) {
    if (sequence === loadSequence) loadError.value = report(error)
  } finally { if (sequence === loadSequence) loading.value = false }
}
watch(() => props.token, () => {
  sources.value = []; configs.value = []; connected.value = []; trial.value = undefined; choosing.value = false; sharedAllowed.value = false
  editing.value = confirming.value = saving.value = false
  search.value = feedback.value = ''
  filter.value = 'all'
  void refresh()
}, { immediate: true })

function open(source?: Source, config?: Config) {
  original.value = config
  const first = source ?? sources.value[0]
  form.value = {
    name: config?.name ?? first?.name ?? '', description: config?.description ?? '',
    scope: config?.scope ?? 'personal', source_id: config?.source_id ?? first?.id ?? '',
    fixed: { ...config?.fixed_args },
  }
  formError.value = feedback.value = ''
  editing.value = true
}
function chooseSource() {
  form.value.fixed = {}
  form.value.name = selected.value?.name ?? ''
}
function toggleParam(name: string, spec: Parameter) {
  if (Object.hasOwn(form.value.fixed, name)) { delete form.value.fixed[name]; return }
  form.value.fixed[name] = spec.enum?.[0] ?? spec.default ?? (
    spec.type === 'boolean' ? false : spec.type === 'string' ? '' : spec.minimum ?? 0)
}
function startTrial(row: Row) {
  if (row.connection) {
    trial.value = {id:row.id, name:row.name, schema:row.connection.input_schema}
    return
  }
  if (!row.source) return
  const fixed = row.config?.fixed_args || {}
  const schema = row.source.parameters
  trial.value = { id:row.id, name:row.name, schema:{
    ...schema, properties:Object.fromEntries(Object.entries(schema.properties).filter(([key]) => !(key in fixed))),
    required:(schema.required || []).filter(key => !(key in fixed)),
  }}
}
function askRemove(row: Config) {
  removal.value = row
  formError.value = feedback.value = ''
  confirming.value = true
}
async function save() {
  if (saving.value || !selected.value || !form.value.name.trim()) return
  const token = props.token
  saving.value = true
  formError.value = ''
  const item = original.value
  const values = { name: form.value.name.trim(), description: form.value.description.trim(), fixed_args: form.value.fixed }
  try {
    const result = item
      ? await request<Config>('/agent-tools/' + item.id, 'PATCH', { ...values, revision: item.revision }, token)
      : await request<Config>('/agent-tools', 'POST', { ...values, scope: form.value.scope, source_id: form.value.source_id }, token)
    if (props.token !== token) return
    editing.value = false
    feedback.value = '已保存工具「' + result.name + '」。'
    if (!item) { filter.value = result.scope; search.value = '' }
    await refresh()
  } catch (error) {
    if (props.token === token) {
      formError.value = report(error)
      if (error instanceof ApiError && [404, 409].includes(error.status)) await refresh()
    }
  } finally { if (props.token === token) saving.value = false }
}
async function remove() {
  const item = removal.value
  if (!item || saving.value) return
  const token = props.token
  saving.value = true
  formError.value = ''
  try {
    await request('/agent-tools/' + item.id + '?revision=' + item.revision, 'DELETE', undefined, token)
    if (props.token !== token) return
    confirming.value = false
    feedback.value = '已移除工具「' + item.name + '」。'
    await refresh()
  } catch (error) {
    if (props.token === token) {
      formError.value = report(error)
      if (error instanceof ApiError && [404, 409].includes(error.status)) await refresh()
    }
  } finally { if (props.token === token) saving.value = false }
}
</script>

<template>
  <section class="integrated-tools" aria-labelledby="int-tools-title">
    <header class="it-head">
      <div><h1 id="int-tools-title">工具目录</h1><p>管理 Agent 和工作流可调用的工具，可在此试运行并查看返回结果。</p></div>
      <ElButton type="primary" @click="choosing = true">新建工具</ElButton>
    </header>
    <div class="it-toolbar">
      <div class="it-filters" role="group" aria-label="筛选工具范围">
        <button v-for="tab in filters" :key="tab.id" type="button" :aria-pressed="filter === tab.id" @click="filter = tab.id">{{ tab.label }}</button>
      </div>
      <label class="it-search"><span class="sr-only">搜索工具或来源</span><input v-model="search" type="search" placeholder="搜索工具或来源"></label>
    </div>
    <p v-if="feedback" class="notice" role="status">{{ feedback }}</p>
    <p v-if="loadError" class="notice negative" role="alert">{{ loadError }} <button class="text-button" type="button" @click="refresh">重试</button></p>
    <p v-if="loading && !rows.length" class="directory-empty" role="status">正在加载工具…</p>
    <p v-else-if="!loadError && !matches.length" class="directory-empty">{{ search ? '未找到匹配的工具。' : filter === 'personal' ? '还没有个人工具。选择「新建工具」配置第一个操作。' : '此范围暂无可用工具。' }}</p>
    <table v-if="matches.length" class="directory-table jobs-table">
      <caption class="sr-only">工具目录</caption>
      <thead><tr><th scope="col">工具名称</th><th scope="col">来源操作</th><th scope="col">范围</th><th scope="col">操作</th></tr></thead>
      <tbody><tr v-for="row in matches" :key="row.id">
        <td data-label="工具名称"><div class="name-cell"><strong>{{ row.name }}</strong><small v-if="row.description">{{ row.description }}</small></div></td>
        <td data-label="来源操作">{{ row.connection?.group || (row.scope === 'source' ? row.source?.group : row.source?.name || '来源已不可用') }}</td>
        <td data-label="范围">{{ row.scope === 'source' ? (row.id.startsWith('api_') ? '已接入服务' : '平台内置') : scopes[row.scope] }}</td>
        <td data-label="操作"><div class="it-actions">
          <button v-if="row.connection || row.source" class="text-button" type="button" :aria-label="'测试 ' + row.name" @click="startTrial(row)">测试</button>
          <a v-if="row.connection" class="text-button" :href="toolHome + '/' + connectedTab(row.id)">查看来源</a>
          <button v-if="row.scope === 'source'" class="text-button" :aria-label="'配置 ' + row.name" type="button" @click="open(row.source)">配置工具</button>
          <template v-if="row.config?.can_manage">
            <button v-if="row.source" class="text-button" type="button" :aria-label="'编辑 ' + row.name" @click="open(row.source, row.config)">编辑</button>
            <button class="text-button it-remove" type="button" :aria-label="'移除 ' + row.name" @click="askRemove(row.config)">移除</button>
          </template>

        </div></td>
      </tr></tbody>
    </table>
  </section>

  <ToolTrial v-if="trial" :tool="trial" :token="token" @close="trial=undefined" @ended="emit('ended',$event)"/>
  <ElDialog v-model="choosing" title="新建工具" width="min(520px, 94vw)" align-center destroy-on-close>
    <div class="tool-choices">
      <a v-for="choice in choices" :key="choice.tab" :href="toolHome + '/' + choice.tab + '?new=1'">
        <strong>{{ choice.title }}</strong><small>{{ choice.detail }}</small>
      </a>
      <button type="button" :disabled="!sources.length" @click="choosing=false;open()">
        <strong>配置现有操作</strong><small>选择平台内置或运维接入的操作，预设调用参数。</small>
      </button>
    </div>
  </ElDialog>
  <ElDialog v-model="editing" :title="original ? '编辑工具' : '新建工具'" width="min(590px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving">
    <form class="it-form" @submit.prevent="save">
      <fieldset :disabled="saving">
        <label>来源操作<select v-model="form.source_id" required :disabled="!!original" @change="chooseSource">
          <option v-for="item in sources" :key="item.id" :value="item.id">{{ item.name }} · {{ item.group }}</option>
        </select><small v-if="selected">{{ selected.description }}</small></label>
        <label>工具名称<input v-model="form.name" maxlength="80" required></label>
        <label>用途说明<textarea v-model="form.description" rows="2" maxlength="1000" :placeholder="selected?.description"></textarea></label>
        <label>可见范围<select v-model="form.scope" :disabled="!!original || !admin || !sharedAllowed">
          <option value="personal">仅自己</option><option v-if="(admin && sharedAllowed) || form.scope === 'shared'" value="shared">平台共享</option>
        </select></label>
        <div v-if="selected && Object.keys(selected.parameters.properties).length" class="it-params">
          <h3>固定参数</h3><p>勾选后使用指定值，其余参数由 Agent 调用时填写。</p>
          <div v-for="(spec, key) in selected.parameters.properties" :key="key" class="it-param">
            <label class="it-check"><input type="checkbox" :checked="fixedKeys.has(key)" @change="toggleParam(key, spec)">
              <span>{{ key }}<small v-if="spec.description">{{ spec.description }}</small></span>
            </label>
            <template v-if="fixedKeys.has(key)">
              <select v-if="spec.enum" v-model="form.fixed[key]" :aria-label="key + ' 固定值'">
                <option v-for="item in spec.enum" :key="String(item)" :value="item">{{ item }}</option>
              </select>
              <select v-else-if="spec.type === 'boolean'" v-model="form.fixed[key]" :aria-label="key + ' 固定值'">
                <option :value="true">是</option><option :value="false">否</option>
              </select>
              <input v-else-if="spec.type === 'integer' || spec.type === 'number'" v-model.number="form.fixed[key]"
                type="number" :min="spec.minimum" :max="spec.maximum" :step="spec.type === 'integer' ? 1 : 'any'" :aria-label="key + ' 固定值'" required>
              <input v-else v-model="form.fixed[key]" :maxlength="spec.maxLength" :minlength="spec.minLength" :required="!!spec.minLength" :aria-label="key + ' 固定值'">
            </template>
          </div>
        </div>
      </fieldset>
      <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
      <div class="it-footer"><ElButton :disabled="saving" @click="editing = false">取消</ElButton>
        <ElButton type="primary" native-type="submit" :loading="saving" :disabled="!selected || !form.name.trim()">保存工具</ElButton></div>
    </form>
  </ElDialog>
  <ElDialog v-model="confirming" title="移除工具" width="min(440px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving">
    <p>移除「{{ removal?.name }}」后，所有引用它的 Agent 草稿会同时移除这个工具。</p>
    <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
    <template #footer><ElButton :disabled="saving" @click="confirming = false">取消</ElButton>
      <ElButton type="danger" :loading="saving" @click="remove">确认移除</ElButton></template>
  </ElDialog>
</template>

<style scoped>
.tool-choices { display:grid;gap:8px }
.tool-choices a,.tool-choices button { display:grid;gap:5px;text-align:left;text-decoration:none;color:var(--ink);border:1px solid var(--line);border-radius:8px;background:#fff;padding:12px 14px;font:inherit;cursor:pointer }
.tool-choices small { color:var(--muted) }.tool-choices a:hover,.tool-choices button:hover {background:#f1f6fd;border-color:var(--link)}
.integrated-tools { min-width: 0; color: var(--ink); }
.it-head, .it-toolbar, .it-actions, .it-footer { display: flex; align-items: center; gap: 12px; }
.it-head, .it-toolbar { flex-wrap: wrap; justify-content: space-between; }
.it-head h1, .it-params h3 { margin: 0; color: var(--ink); }
.it-head p, .it-params p { margin: 6px 0 0; color: var(--muted); font-size: .9rem; }
.it-toolbar { padding: 18px 0 12px; border-bottom: 1px solid var(--line); }
.it-filters { display: flex; flex-wrap: wrap; gap: 4px; }
.it-filters button { padding: 8px 12px; border: 1px solid transparent; color: var(--muted); background: transparent; border-radius: 6px; }
.it-filters button[aria-pressed=true] { color: var(--link); background: #edf5ff; border-color: var(--line); font-weight: 650; }
.it-search input, .it-form select, .it-form textarea, .it-form input:not([type=checkbox]) {
  box-sizing: border-box; width: 100%; min-height: 38px; padding: 8px 10px; border: 1px solid var(--line);
  border-radius: 6px; color: var(--ink); background: white; font: inherit;
}
.it-form select:focus-visible, .it-form textarea:focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }
.it-actions { flex-wrap: wrap; gap: 8px; font-size: .86rem; }
.it-actions span, .it-form small { color: var(--muted); }
.it-remove { color: #a03436; }
.it-form fieldset { display: grid; min-width: 0; gap: 14px; border: 0; padding: 0; margin: 0; }
.it-form fieldset > label { display: grid; gap: 5px; font-weight: 620; }
.it-form small { display: block; font-weight: 400; }
.it-form textarea { resize: vertical; }
.it-params { padding-top: 12px; border-top: 1px solid var(--line); }
.it-params h3 { font-size: .98rem; }
.it-params p { margin-bottom: 8px; }
.it-check { display: flex; align-items: center; gap: 8px; cursor: pointer; overflow-wrap: anywhere; }
.it-param { display: grid; grid-template-columns: minmax(0,1fr) minmax(115px, 45%); align-items: center; gap: 8px; min-height: 42px; }
.it-footer { justify-content: flex-end; margin-top: 18px; }
.name-cell small { overflow-wrap: anywhere; white-space: normal; }
@media (max-width: 600px) { .it-search { width: 100%; } .it-filters button { padding-inline: 8px; } }
</style>
