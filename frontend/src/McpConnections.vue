<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'

type Scope = 'personal' | 'shared'
type SecretAction = 'keep' | 'replace' | 'clear'
interface Schema {
  type?: string | string[]
  properties?: Record<string, Schema>
  required?: string[]
  enum?: unknown[]
  default?: unknown
  minimum?: number
  [key: string]: unknown
}
interface Tool { id: string; name: string; description: string; input_schema: Schema }
interface Connection {
  id: string; name: string; scope: Scope; endpoint_hint: string; timeout_seconds: number
  has_bearer: boolean; has_headers: boolean; revision: number; can_manage: boolean
  last_refreshed_at: string; tools: Tool[]
}
interface HeaderRow { id: number; name: string; value: string }
const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const endpoint = '/mcp-connections'
const rows = ref<Connection[]>([])
const sharedAllowed = ref(false)
const query = ref('')
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const formError = ref('')
const feedback = ref('')
const expanded = ref('')
const dialog = ref<'create' | 'edit' | 'remove' | 'tool' | null>(null)
const selection = ref<Connection>()
const selectedTool = ref<Tool>()
const argsText = ref('{}')
const result = ref('')
const changeUrl = ref(false)
const bearerMode = ref<SecretAction>('keep')
const headerMode = ref<SecretAction>('keep')
const headerRows = ref<HeaderRow[]>([])
let nextHeader = 0
const form = ref(blank())
function blank() { return { name: '', url: '', scope: 'personal' as Scope, timeout_seconds: 15, bearer_token: '' } }
const keepAllowed = computed(() => dialog.value === 'edit' && !changeUrl.value)
const filtered = computed(() => {
  const term = query.value.trim().toLowerCase()
  return rows.value.flatMap(item => {
    if ([item.name, item.endpoint_hint].some(text => text.toLowerCase().includes(term))) return [{ item, tools: item.tools }]
    const tools = item.tools.filter(tool => [tool.name, tool.description].some(text => text.toLowerCase().includes(term)))
    return tools.length ? [{ item, tools }] : []
  })
})
const timeoutMs = 70_000
const errors: Record<string, string> = {
  MCP_AUTH_FAILED: '服务拒绝了身份凭据，请核对 URL、Bearer 或请求头。',
  MCP_UNAVAILABLE: '无法连接 MCP 服务，请检查地址、网络和超时设置。',
  MCP_PROTOCOL_INVALID: '服务未返回兼容的 MCP 响应，请核对 Streamable HTTP 端点和工具能力。',
  MCP_REDIRECT_DENIED: '服务返回了重定向，请填写最终端点地址。',
  MCP_REMOTE_ERROR: 'MCP 服务拒绝了协议请求，请核对该服务配置。',
  MCP_TOOL_ERROR: 'MCP 服务报告工具执行失败，请核对输入参数。',
  MCP_RESULT_TOO_LARGE: '服务响应过大，请缩小查询范围。',
}
function report(e: unknown) {
  if (e instanceof ApiError) {
    if (e.status === 401) emit('ended', '登录已过期，请重新登录。')
    return errors[e.code] ?? e.message
  }
  return e instanceof Error ? e.message : '请求失败，请稍后重试。'
}
let sequence = 0
async function refresh() {
  const seq = ++sequence
  loading.value = true
  error.value = ''
  try {
    const response = await request<{items: Connection[]; can_manage_shared: boolean}>(endpoint, 'GET', undefined, props.token)
    if (seq === sequence) { rows.value = response.items; sharedAllowed.value = response.can_manage_shared }
  } catch (e) { if (seq === sequence) error.value = report(e) }
  finally { if (seq === sequence) loading.value = false }
}
function clearSecrets() { form.value.url = ''; form.value.bearer_token = ''; headerRows.value = [] }
function close() {
  dialog.value = null
  clearSecrets()
  formError.value = result.value = ''
}
watch(() => props.token, () => {
  sequence++
  busy.value = sharedAllowed.value = false
  rows.value = []
  selection.value = selectedTool.value = undefined
  feedback.value = query.value = expanded.value = ''
  close()
  void refresh()
}, { immediate: true })
function openEdit(item?: Connection) {
  if (busy.value) return
  form.value = blank()
  selection.value = item
  if (item) Object.assign(form.value, { name: item.name, scope: item.scope, timeout_seconds: item.timeout_seconds })
  headerRows.value = []
  changeUrl.value = false
  bearerMode.value = headerMode.value = item ? 'keep' : 'replace'
  formError.value = feedback.value = ''
  dialog.value = item ? 'edit' : 'create'
}
function openCreate() { openEdit() }
defineExpose({ openCreate })
function switchUrl() {
  clearSecrets()
  if (changeUrl.value) {
    bearerMode.value = selection.value?.has_bearer ? 'replace' : 'clear'
    headerMode.value = selection.value?.has_headers ? 'replace' : 'clear'
    if (headerMode.value === 'replace') addHeader()
  } else {
    bearerMode.value = headerMode.value = 'keep'
  }
}
function addHeader() { headerRows.value.push({ id: ++nextHeader, name: '', value: '' }) }
function switchHeaders() {
  headerRows.value = []
  if (headerMode.value === 'replace') addHeader()
}
function headersValue() {
  const entries = headerRows.value.map(row => [row.name.trim(), row.value] as const)
  if (dialog.value === 'edit' && headerMode.value === 'replace' && !entries.length) throw new Error('请添加请求头，或选择清除已保存的请求头。')
  if (entries.some(([name, value]) => !name || !value.trim())) throw new Error('请填写每行请求头的名称和值。')
  if (new Set(entries.map(([name]) => name.toLowerCase())).size !== entries.length) throw new Error('请求头名称不能重复。')
  return Object.fromEntries(entries)
}
function changePayload() {
  const isNew = dialog.value === 'create'
  const payload: Record<string, unknown> = { name: form.value.name.trim(), timeout_seconds: form.value.timeout_seconds }
  if (isNew) payload.scope = form.value.scope
  else payload.revision = selection.value!.revision
  if (isNew || changeUrl.value) {
    const address = form.value.url.trim()
    let parsed: URL
    try { parsed = new URL(address) } catch { throw new Error('请填写完整的 HTTP(S) 端点地址。') }
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || address.includes('#')) throw new Error('端点地址须使用 HTTP(S)，且不含用户名、密码或片段。')
    payload.url = address
  }
  if (isNew || bearerMode.value !== 'keep') payload.bearer_token = bearerMode.value === 'clear' ? '' : form.value.bearer_token.trim()
  if (isNew || headerMode.value !== 'keep') payload.headers = headerMode.value === 'clear' ? {} : headersValue()
  return payload
}
function showRemove(item: Connection) {
  selection.value = item
  formError.value = feedback.value = ''
  dialog.value = 'remove'
}
function sample(schema: Schema, depth = 0): unknown {
  if (!schema || typeof schema !== 'object') return null
  if (schema.default !== undefined) return schema.default
  if (schema.enum?.length) return schema.enum[0]
  if (schema.type === 'object' || schema.properties) {
    if (depth >= 3) return {}
    const required = Array.isArray(schema.required) ? schema.required.filter(name => typeof name === 'string') : []
    return Object.fromEntries(required.map(name => [name, sample(schema.properties?.[name] ?? {}, depth + 1)]))
  }
  if (schema.type === 'array') return []
  if (schema.type === 'number' || schema.type === 'integer') return schema.minimum ?? 0
  if (schema.type === 'boolean') return false
  return ''
}
function showTool(item: Connection, tool: Tool) {
  selection.value = item
  selectedTool.value = tool
  argsText.value = JSON.stringify(sample(tool.input_schema), null, 2)
  result.value = formError.value = feedback.value = ''
  dialog.value = 'tool'
}
async function submit() {
  if (busy.value) return
  const token = props.token
  const item = selection.value
  busy.value = true
  formError.value = ''
  try {
    if (dialog.value === 'create' || dialog.value === 'edit') {
      const saved = await request<Connection>(item ? endpoint + '/' + item.id : endpoint, item ? 'PATCH' : 'POST', changePayload(), token, undefined, timeoutMs)
      if (props.token !== token) return
      expanded.value = saved.id
      query.value = ''
      feedback.value = '已保存「' + saved.name + '」，发现 ' + saved.tools.length + ' 个工具。'
    } else if (dialog.value === 'remove' && item) {
      await request(endpoint + '/' + item.id + '?revision=' + item.revision, 'DELETE', undefined, token)
      if (props.token !== token) return
      feedback.value = '已删除连接「' + item.name + '」。'
    } else if (dialog.value === 'tool' && item && selectedTool.value) {
      result.value = ''
      let args: unknown
      try { args = JSON.parse(argsText.value) } catch { throw new Error('请填写有效的 JSON 对象。') }
      if (!args || Array.isArray(args) || typeof args !== 'object') throw new Error('工具参数须为 JSON 对象。')
      const data = await request<{result: unknown}>(endpoint + '/' + item.id + '/tools/' + selectedTool.value.id + '/test', 'POST', { arguments: args }, token, undefined, timeoutMs)
      if (props.token === token) result.value = JSON.stringify(data.result, null, 2)
      return
    }
    close()
    await refresh()
  } catch (e) {
    if (props.token === token) {
      formError.value = report(e)
      if (e instanceof ApiError && [404, 409].includes(e.status)) await refresh()
    }
  } finally { if (props.token === token) busy.value = false }
}
async function check(item: Connection, action: 'test' | 'refresh') {
  if (busy.value) return
  const token = props.token
  busy.value = true
  feedback.value = error.value = ''
  try {
    const url = endpoint + '/' + item.id + '/' + action
    if (action === 'test') {
      const data = await request<{tool_count: number; protocol_version: string}>(url, 'POST', {}, token, undefined, timeoutMs)
      if (token === props.token) feedback.value = '「' + item.name + '」连接成功，协议版本 ' + data.protocol_version + '，发现 ' + data.tool_count + ' 个工具。'
    } else {
      const saved = await request<Connection>(url, 'POST', { revision: item.revision }, token, undefined, timeoutMs)
      if (token !== props.token) return
      feedback.value = '已刷新「' + saved.name + '」，当前有 ' + saved.tools.length + ' 个工具。'
      await refresh()
    }
  } catch (e) {
    if (token === props.token) {
      const message = report(e)
      if (e instanceof ApiError && [404, 409].includes(e.status)) await refresh()
      error.value = message
    }
  } finally { if (token === props.token) busy.value = false }
}
</script>

<template>
  <section class="mcp" aria-labelledby="mcp-title">
    <header class="mcp-head"><div><h1 id="mcp-title">MCP 服务</h1><p>连接 Streamable HTTP 服务，发现并测试 Agent 和工作流可调用的工具。</p></div>
      <ElButton type="primary" :disabled="busy" @click="openCreate">添加 MCP 服务</ElButton></header>
    <input v-model="query" class="mcp-search" type="search" aria-label="搜索 MCP 服务或工具" placeholder="搜索服务、地址或工具名称">
    <p v-if="feedback" role="status" class="notice">{{ feedback }}</p>
    <p v-if="error" role="alert" class="notice negative">{{ error }} <button class="text-button" type="button" @click="refresh">重新加载</button></p>
    <p v-if="loading && !rows.length" class="directory-empty" role="status">正在加载 MCP 服务…</p>
    <p v-else-if="!error && !filtered.length" class="directory-empty">{{ query ? '没有匹配的 MCP 服务或工具。' : '还没有可用的 MCP 服务。' }}</p>
    <section v-for="{ item, tools } in filtered" :key="item.id" class="mcp-card">
      <div class="mcp-row"><div><h3>{{ item.name }}</h3><code>{{ item.endpoint_hint }}</code></div>
        <span>{{ item.scope === 'shared' ? '平台共享' : '仅自己' }} · {{ item.timeout_seconds }} 秒</span></div>
      <div class="mcp-actions">
        <button type="button" class="text-button" :disabled="busy" :aria-label="'测试连接 ' + item.name" @click="check(item, 'test')">测试连接</button>
        <template v-if="item.can_manage">
          <button type="button" class="text-button" :disabled="busy" :aria-label="'刷新工具 ' + item.name" @click="check(item, 'refresh')">刷新工具</button>
          <button type="button" class="text-button" :disabled="busy" :aria-label="'编辑 ' + item.name" @click="openEdit(item)">编辑</button>
          <button type="button" class="text-button mcp-danger" :disabled="busy" :aria-label="'删除 ' + item.name" @click="showRemove(item)">删除</button>
        </template>
      </div>
      <details class="mcp-list" :open="expanded === item.id || !!query.trim()"><summary>可用工具（{{ item.tools.length }}）</summary>
        <p v-if="!tools.length">服务尚未提供工具。</p>
        <div v-for="tool in tools" :key="tool.id" class="mcp-tool"><div><strong>{{ tool.name }}</strong><p v-if="tool.description">{{ tool.description }}</p>
          <details><summary>输入 Schema</summary><pre>{{ JSON.stringify(tool.input_schema, null, 2) }}</pre></details></div>
          <button type="button" class="text-button" :disabled="busy" :aria-label="'测试工具 ' + tool.name" @click="showTool(item, tool)">测试工具</button>
        </div>
      </details>
    </section>
  </section>
  <ElDialog :model-value="dialog !== null" :title="dialog === 'create' ? '添加 MCP 服务' : dialog === 'edit' ? '编辑 MCP 服务' : dialog === 'tool' ? '测试 · ' + selectedTool?.name : '删除 MCP 服务'"
    width="min(625px, 94vw)" align-center destroy-on-close :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @update:model-value="value => { if (!value) close() }">
    <form class="mcp-form" @submit.prevent="submit">
      <fieldset v-if="dialog === 'create' || dialog === 'edit'" :disabled="busy">
        <label>服务名称<input v-model="form.name" maxlength="80" required></label>
        <div class="mcp-pair"><label>可见范围<select v-model="form.scope" :disabled="dialog === 'edit' || !admin || !sharedAllowed"><option value="personal">仅自己</option><option v-if="form.scope === 'shared' || (admin && sharedAllowed)" value="shared">平台共享</option></select></label>
          <label>超时（秒）<input v-model.number="form.timeout_seconds" type="number" min="1" max="60" step="1" required></label></div>
        <div v-if="dialog === 'edit'" class="mcp-current"><span>已保存的端点</span><code>{{ selection?.endpoint_hint }}</code>
          <label class="mcp-inline"><input v-model="changeUrl" type="checkbox" @change="switchUrl">更换完整 URL</label></div>
        <label v-if="dialog === 'create' || changeUrl">端点 URL<input v-model="form.url" type="password" autocomplete="new-password" spellcheck="false" required maxlength="8192" placeholder="https://example.com/mcp">
          <small>可包含服务商提供的查询密钥。保存后仅显示协议、主机和端口。内网或 HTTP 地址需由管理员批准。</small></label>
        <div class="mcp-field"><label v-if="dialog === 'edit'">Bearer 凭据<select v-model="bearerMode" aria-label="Bearer 凭据" @change="form.bearer_token = ''">
          <option v-if="keepAllowed" value="keep">{{ selection?.has_bearer ? '保留已保存的令牌' : '保持无令牌' }}</option><option value="replace">填写新令牌</option><option value="clear">不使用令牌</option>
        </select></label>
          <label v-if="bearerMode === 'replace'">{{ dialog === 'create' ? 'Bearer 令牌（可选）' : '新 Bearer 令牌' }}<input v-model="form.bearer_token" type="password" autocomplete="new-password" maxlength="8192" :required="dialog === 'edit'"></label>
        </div>
        <div class="mcp-field"><label v-if="dialog === 'edit'">自定义请求头<select v-model="headerMode" aria-label="自定义请求头" @change="switchHeaders">
          <option v-if="keepAllowed" value="keep">{{ selection?.has_headers ? '保留已保存的请求头' : '保持无请求头' }}</option><option value="replace">替换全部请求头</option><option value="clear">不使用自定义请求头</option>
        </select></label>
          <template v-if="headerMode === 'replace'"><strong>{{ dialog === 'create' ? '自定义请求头（可选）' : '新请求头' }}</strong>
            <div v-for="(header, index) in headerRows" :key="header.id" class="mcp-header-row">
              <label>请求头名称<input v-model="header.name" maxlength="80" placeholder="X-API-Key" required></label>
              <label>请求头值<input v-model="header.value" type="password" autocomplete="new-password" maxlength="8192" required></label>
              <button type="button" class="text-button mcp-danger" :aria-label="'移除第 ' + (index + 1) + ' 行请求头'" @click="headerRows.splice(index, 1)">移除</button>
            </div>
            <button v-if="headerRows.length < 24" type="button" class="text-button mcp-add" @click="addHeader">添加请求头</button>
          </template>
        </div>
      </fieldset>
      <template v-if="dialog === 'tool' && selectedTool"><p>{{ selectedTool.description }}</p><details><summary>输入 Schema</summary><pre>{{ JSON.stringify(selectedTool.input_schema, null, 2) }}</pre></details>
        <label>参数 JSON<textarea v-model="argsText" rows="5" spellcheck="false" required :disabled="busy"></textarea></label>
        <div v-if="result" role="status"><strong>服务返回</strong><pre>{{ result }}</pre></div>
      </template>
      <p v-if="dialog === 'remove'">删除「{{ selection?.name }}」及其工具目录？Agent 草稿将移除对应绑定；工作流节点需要重新选择工具。</p>
      <p v-if="formError" role="alert" class="notice negative">{{ formError }}</p>
      <footer><ElButton :disabled="busy" @click="close">{{ dialog === 'tool' ? '关闭' : '取消' }}</ElButton>
        <ElButton native-type="submit" :type="dialog === 'remove' ? 'danger' : 'primary'" :loading="busy">{{ dialog === 'remove' ? '确认删除' : dialog === 'tool' ? '执行工具' : '保存并发现工具' }}</ElButton>
      </footer>
    </form>
  </ElDialog>
</template>

<style scoped>
.mcp { min-width:0; color:var(--ink); }
.mcp-head,.mcp-row,.mcp-actions,.mcp-tool,.mcp-form footer { display:flex;align-items:center;gap:10px; }
.mcp-head,.mcp-row,.mcp-tool { justify-content:space-between; }
.mcp-head,.mcp-row,.mcp-actions { flex-wrap:wrap; }
.mcp h1,.mcp h3,.mcp-form p { margin:0; }
.mcp h3 { font-size:1.02rem; overflow-wrap:anywhere; }
.mcp p,.mcp code,.mcp-row > span,.mcp-form small { overflow-wrap:anywhere; }
.mcp-head p,.mcp-row > span,.mcp-tool p,.mcp-form small,.mcp-current > span { color:var(--muted);font-size:.88rem;line-height:1.5; }
.mcp-head p,.mcp-tool p { margin:4px 0; }
.mcp-search,.mcp-form input:not([type=checkbox]),.mcp-form select,.mcp-form textarea { box-sizing:border-box;width:100%;min-height:38px;padding:8px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--ink);font:inherit; }
.mcp-search { width:min(100%,340px);margin:16px 0; }
.mcp-card { border-top:1px solid var(--line);padding:15px 0; }
.mcp-actions { margin:5px 0; }
.mcp-danger { color:#9d3438; }
.mcp summary,.mcp-form summary { padding:6px 0;cursor:pointer; }
.mcp-list { padding-left:4px; }
.mcp-tool { align-items:start;padding:7px 0 7px 12px;border-top:1px solid var(--line); }
.mcp-tool > div { min-width:0;overflow-wrap:anywhere; }
.mcp-tool > button { flex:none; }
.mcp pre,.mcp-form pre { max-height:260px;overflow:auto;background:#f1f5fa;padding:10px;margin:5px 0;white-space:pre-wrap;overflow-wrap:anywhere; }
.mcp-form,.mcp-form fieldset { display:grid;gap:14px; }
.mcp-form fieldset { min-width:0;margin:0;padding:0;border:0; }
.mcp-form label,.mcp-current,.mcp-field { display:grid;gap:5px; }
.mcp-form label,.mcp-field > strong { font-weight:600; }
.mcp-form small { font-weight:400; }
.mcp-pair,.mcp-header-row { display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px; }
.mcp-header-row { grid-template-columns:minmax(0,1fr) minmax(0,1.25fr) auto;align-items:end; }
.mcp-header-row button { min-height:38px; }
.mcp-current { padding:10px 12px;border:1px solid var(--line);border-radius:6px; }
.mcp-current code { overflow-wrap:anywhere; }
.mcp-form .mcp-inline { display:flex;align-items:center;gap:7px; }
.mcp-add { justify-self:start; }
.mcp-form footer { justify-content:flex-end; }
.mcp-form textarea { resize:vertical;font-family:monospace; }
@media(max-width:520px){.mcp-header-row { grid-template-columns:minmax(0,1fr) auto; }.mcp-header-row label:first-child{grid-column:1/-1}.mcp-row > div{max-width:100%}}
</style>
