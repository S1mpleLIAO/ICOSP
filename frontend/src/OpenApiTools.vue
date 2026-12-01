<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'

type Scalar = string | number | boolean
interface Parameter { type: string; description?: string; enum?: Scalar[]; minimum?: number; maximum?: number; minLength?: number; maxLength?: number }
interface Operation { id: string; name: string; description: string; path: string; operation_id: string
  input_schema: { properties: Record<string, Parameter>; required?: string[] } }
interface Import { id: string; name: string; scope: 'personal' | 'shared'; endpoint_hint: string; has_key: boolean;
  trust_internal: boolean; tools: Operation[]; can_manage: boolean; skipped_methods: number }
const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const list = ref<Import[]>([])
const search = ref('')
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const formError = ref('')
const canPublish = ref(false)
const dialog = ref<'import' | 'test' | 'remove' | null>(null)
const group = ref<Import>()
const operation = ref<Operation>()
const justAdded = ref('')
const input = ref('{}')
const output = ref('')
const form = ref(blank())
function blank() { return { name: '', scope: 'personal' as Import['scope'], base_url: '', schema_json: '', api_key: '', auth_header: 'Authorization', trust_internal: false } }
const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  return list.value.flatMap(item => {
    if ([item.name, item.endpoint_hint].some(value => value.toLowerCase().includes(term))) return [item]
    const tools = item.tools.filter(tool => [tool.name, tool.operation_id, tool.path].some(value => value.toLowerCase().includes(term)))
    return tools.length ? [{ ...item, tools }] : []
  })
})
const parameterNames: Record<string,string> = { string: '字符串', integer: '整数', number: '数值', boolean: '布尔值' }
function constraints(parameter: Parameter) {
  if (parameter.enum) return '可选 ' + parameter.enum.join(' / ')
  return [parameter.minimum === undefined ? '' : '最小值 ' + parameter.minimum,
    parameter.maximum === undefined ? '' : '最大值 ' + parameter.maximum,
    parameter.minLength === undefined ? '' : '最短 ' + parameter.minLength + ' 字符',
    parameter.maxLength === undefined ? '' : '最长 ' + parameter.maxLength + ' 字符'].filter(Boolean).join('，')
}
function report(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('ended', '登录已过期，请重新登录。')
  return e instanceof Error ? e.message : '请求失败，请稍后重试。'
}
let sequence = 0
async function refresh() {
  const seq = ++sequence
  loading.value = true
  error.value = ''
  try {
    const data = await request<{items: Import[]; can_manage_shared: boolean}>('/openapi-imports', 'GET', undefined, props.token)
    if (seq === sequence) { list.value = data.items; canPublish.value = data.can_manage_shared }
  } catch (e) { if (seq === sequence) error.value = report(e) }
  finally { if (seq === sequence) loading.value = false }
}
watch(() => props.token, () => {
  form.value = blank()
  search.value = notice.value = output.value = ''
  list.value = []; group.value = undefined; operation.value = undefined; dialog.value = null; busy.value = false; canPublish.value = false
  void refresh()
}, { immediate: true })
function openImport() {
  form.value = blank()
  formError.value = notice.value = ''
  dialog.value = 'import'
}
defineExpose({ openImport })
function openTest(collection: Import, item: Operation) {
  group.value = collection
  operation.value = item
  const example: Record<string, Scalar> = {}
  for (const key of item.input_schema.required ?? []) {
    const spec = item.input_schema.properties[key]
    if (spec) example[key] = spec.enum?.[0] ?? (spec.type === 'string' ? '' : spec.type === 'boolean' ? false : spec.minimum ?? 0)
  }
  input.value = JSON.stringify(example, null, 2)
  output.value = formError.value = ''
  dialog.value = 'test'
}
function askRemove(item: Import) {
  group.value = item
  formError.value = ''
  dialog.value = 'remove'
}
async function submit() {
  if (busy.value) return
  const token = props.token
  formError.value = ''
  busy.value = true
  try {
    if (dialog.value === 'import') {
      try { JSON.parse(form.value.schema_json) } catch { throw new Error('OpenAPI 文档不是有效 JSON，请检查引号、逗号与括号。') }
      const item = await request<Import>('/openapi-imports', 'POST', form.value, token)
      if (token !== props.token) return
      justAdded.value = item.id
      form.value = blank()
      search.value = ''
      notice.value = '已导入「' + item.name + '」的 ' + item.tools.length + ' 个 GET 操作。'
      if (item.skipped_methods) notice.value += ' 已跳过 ' + item.skipped_methods + ' 个其他方法。'
    } else if (dialog.value === 'test' && group.value && operation.value) {
      output.value = ''
      let args: unknown
      try { args = JSON.parse(input.value) } catch { throw new Error('请填写有效的 JSON 对象参数。') }
      if (!args || Array.isArray(args) || typeof args !== 'object') throw new Error('工具参数须为 JSON 对象。')
      const response = await request<{result: unknown}>('/openapi-imports/' + group.value.id + '/tools/' + operation.value.id + '/test', 'POST', { arguments: args }, token)
      if (token === props.token) output.value = JSON.stringify(response.result, null, 2)
      return
    } else if (dialog.value === 'remove' && group.value) {
      const name = group.value.name
      await request('/openapi-imports/' + group.value.id, 'DELETE', undefined, token)
      if (token !== props.token) return
      notice.value = '已移除「' + name + '」。'
    }
    dialog.value = null
    await refresh()
  } catch (e) { if (token === props.token) formError.value = report(e) }
  finally { if (token === props.token) busy.value = false }
}
</script>

<template>
  <section class="oas" aria-labelledby="oas-title">
    <header class="oas-head"><div><h1 id="oas-title">OpenAPI 工具</h1><p>从服务的接口文档导入查询操作，供 Agent 和工作流选用。</p></div>
      <ElButton type="primary" @click="openImport">导入 OpenAPI</ElButton>
    </header>
    <div class="oas-search"><input v-model="search" type="search" aria-label="搜索 OpenAPI 工具或操作" placeholder="搜索工具集、操作或服务地址"></div>
    <p v-if="error" class="notice negative" role="alert">{{ error }} <button type="button" class="text-button" @click="refresh">重试</button></p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="loading && !list.length" class="directory-empty" role="status">正在加载工具集…</p>
    <p v-else-if="!error && !filtered.length" class="directory-empty">{{ search ? '没有匹配的工具集。' : '还没有导入 OpenAPI 工具集。' }}</p>
    <details v-for="item in filtered" :key="item.id" class="oas-group" :open="justAdded === item.id || !!search.trim()">
      <summary><strong>{{ item.name }}</strong><span>{{ item.scope === 'personal' ? '仅自己' : '平台共享' }} · {{ item.tools.length }} 个操作</span></summary>
      <div class="oas-origin"><code>{{ item.endpoint_hint }}</code><span>{{ item.has_key ? '已配置密钥' : '无密钥' }}</span>
        <button v-if="item.can_manage" type="button" class="text-button oas-remove" :aria-label="'移除 ' + item.name" @click="askRemove(item)">移除工具集</button></div>
      <div v-for="tool in item.tools" :key="tool.id" class="oas-op">
        <details><summary><strong>{{ tool.name }}</strong> <code>GET {{ tool.path }}</code></summary>
          <p>{{ tool.description }}</p><small>操作标识 <code>{{ tool.operation_id }}</code></small>
          <dl v-if="Object.keys(tool.input_schema.properties).length" class="oas-params">
            <div v-for="(spec, key) in tool.input_schema.properties" :key="key">
              <dt><code>{{ key }}</code></dt><dd>{{ parameterNames[spec.type] || spec.type }} · {{ tool.input_schema.required?.includes(key) ? '必填' : '可选' }}
              <small v-if="spec.description">{{ spec.description }}</small><small v-if="constraints(spec)">{{ constraints(spec) }}</small></dd>
            </div>
          </dl><p v-else>此操作无需参数。</p>
        </details>
        <button type="button" class="text-button" :aria-label="'测试 ' + tool.name" @click="openTest(item, tool)">测试</button>
      </div>
    </details>
  </section>
  <ElDialog :model-value="dialog !== null" :title="dialog === 'import' ? '导入 OpenAPI 工具' : dialog === 'test' ? '测试 · ' + operation?.name : '移除工具集'"
    width="min(620px, 94vw)" align-center destroy-on-close :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy"
    @update:model-value="value => { if (!value) { dialog = null; form.api_key = '' } }">
    <form class="oas-form" @submit.prevent="submit">
      <fieldset v-if="dialog === 'import'" :disabled="busy">
        <label>工具集名称<input v-model="form.name" required maxlength="80"></label>
        <label>服务基础地址<input v-model.trim="form.base_url" type="url" required placeholder="https://api.example.com/v1" maxlength="2048">
          <small>所有操作都发送至此地址。地址不能包含密钥、查询或片段。</small></label>
        <div class="oas-pair"><label>服务密钥（可选）<input v-model="form.api_key" type="password" autocomplete="new-password" maxlength="8192"></label>
          <label v-if="form.api_key">密钥请求头<input v-model="form.auth_header" required maxlength="80"><small>Authorization 使用 Bearer，也可填写 X-API-Key。</small></label></div>
        <label>可见范围<select v-model="form.scope" :disabled="!admin || !canPublish"><option value="personal">仅自己</option><option v-if="admin && canPublish" value="shared">平台共享</option></select></label>
        <label v-if="admin && canPublish" class="oas-check"><input v-model="form.trust_internal" type="checkbox">批准此工具集访问指定的内网或 HTTP 服务</label>
        <label>OpenAPI 3 JSON<textarea v-model="form.schema_json" rows="7" required maxlength="512000" spellcheck="false" placeholder="粘贴完整的 OpenAPI 3.0 或 3.1 JSON 文档"></textarea>
          <small>支持 1–100 个 GET，其他方法会跳过。operationId 和参数名以英文字母开头，仅含字母、数字或下划线，最长 60 字符。内联 path/query 参数支持字符串、整数、数值、布尔值、枚举与范围。每个路径变量独占一段。参数引用、请求体和逐操作地址不受支持。</small></label>
      </fieldset>
      <template v-if="dialog === 'test' && operation">
        <code>GET {{ operation.path }}</code><p>{{ operation.description }}</p>
        <label>参数 JSON<textarea v-model="input" required rows="6" spellcheck="false" :disabled="busy"></textarea></label>
        <p v-if="Object.keys(operation.input_schema.properties).length" class="oas-hint">可填写 {{ Object.keys(operation.input_schema.properties).join('、') }}</p>
        <div v-if="output" class="oas-result" role="status"><strong>服务返回</strong><pre>{{ output }}</pre></div>
      </template>
      <p v-if="dialog === 'remove'">移除「{{ group?.name }}」及其全部操作？引用这些操作的 Agent 草稿将同步移除对应绑定，工作流中的相关节点需要重新选择工具。</p>
      <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
      <footer><ElButton :disabled="busy" @click="dialog = null; form.api_key = ''">{{ dialog === 'test' ? '关闭' : '取消' }}</ElButton>
        <ElButton :type="dialog === 'remove' ? 'danger' : 'primary'" native-type="submit" :loading="busy">
          {{ dialog === 'import' ? '导入工具' : dialog === 'test' ? '发送测试' : '确认移除' }}</ElButton></footer>
    </form>
  </ElDialog>
</template>

<style scoped>
.oas { min-width: 0; color: var(--ink); }
.oas-head, .oas-origin, .oas-op, .oas-form footer { display:flex; justify-content:space-between; align-items:center; gap:12px; }
.oas-head { flex-wrap:wrap; }
.oas-head h1, .oas-form p, .oas-op p { margin:0; }
.oas-head p, .oas-op p, .oas small, .oas-form small, .oas-hint, .oas-origin span, summary span { color:var(--muted); font-size:.88rem; }
.oas-head p { margin:6px 0 0; }
.oas-search { margin:16px 0; }
.oas-search input, .oas-form input:not([type=checkbox]), .oas-form textarea, .oas-form select {
  box-sizing:border-box; width:100%; min-height:38px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; background:white; color:var(--ink); font:inherit; }
.oas-search input { width:min(100%,330px); }
.oas-group { border-top:1px solid var(--line); padding:10px 1px; }
.oas-group summary { cursor:pointer; padding:7px 2px; overflow-wrap:anywhere; }
.oas-group summary span { margin-left:12px; }
.oas-origin { justify-content:flex-start; flex-wrap:wrap; padding:6px 0 10px; }
.oas-origin code, .oas-op code { overflow-wrap:anywhere; font-size:.84rem; }
.oas-remove { color:#9d3438; margin-left:auto; }
.oas-op { align-items:flex-start; border-top:1px solid var(--line); padding:7px 0 7px 12px; }
.oas-op > details { flex:1; min-width:0; }
.oas-op > button { flex:none; }
.oas-op p, .oas-op small { display:block; margin:5px 0; }
.oas-params { margin:8px 0; }
.oas-params > div { display:grid; grid-template-columns:minmax(75px, 25%) 1fr; gap:8px; padding:4px 0; }
.oas-params dd { margin:0; overflow-wrap:anywhere; font-size:.85rem; }
.oas-form, .oas-form fieldset { display:grid; gap:14px; }
.oas-form fieldset { border:0; padding:0; margin:0; min-width:0; }
.oas-form label { display:grid; gap:5px; font-weight:600; }
.oas-form small { font-weight:400; line-height:1.5; }
.oas-form textarea { resize:vertical; font-family:monospace; }
.oas-pair { display:flex; flex-wrap:wrap; gap:12px; }
.oas-pair label { flex:1 1 180px; }
.oas-form .oas-check { display:flex; align-items:center; gap:8px; }
.oas-result pre { max-height:260px; overflow:auto; padding:10px; background:#f2f6fa; white-space:pre-wrap; overflow-wrap:anywhere; }
.oas-form footer { justify-content:flex-end; }
</style>
