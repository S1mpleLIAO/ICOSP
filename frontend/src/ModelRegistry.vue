<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'
import Field from './Field.vue'

type Kind = 'llm' | 'embedding'
type Scope = 'shared' | 'private'
interface Model {
  id: string
  name: string
  kind: Kind
  scope: Scope
  base_url: string
  provider_model: string
}
interface Endpoint { base_url: string; source: 'builtin' | 'config' | 'admin'; use_proxy: boolean }
type Result = { kind: 'llm'; text: string } | { kind: 'embedding'; dimension: number; preview: number[] }
const props = withDefaults(defineProps<{ token: string; admin: boolean; view?: 'models' | 'endpoints' }>(), { view: 'models' })
const emit = defineEmits<{ ended: [message: string] }>()
const names = { llm: '大语言模型', embedding: '嵌入模型' }
const rows = ref<Model[]>()
const bases = ref<string[]>([])
const endpoints = ref<Endpoint[]>([])
const managing = ref(false)
const endpointUrl = ref('')
const endpointProxy = ref(false)
const endpointError = ref('')
const sourceName = { builtin: '平台内置', config: '部署配置', admin: '管理员添加' }
const loading = ref(false)
const busy = ref(false)
const creating = ref(false)
const testing = ref(false)
const selection = ref<Model>()
const content = ref('')
const result = ref<Result>()
const loadError = ref('')
const formError = ref('')
const feedback = ref('')
const modelNameError = ref('')
const draft = ref({ name: '', kind: 'llm' as Kind, scope: 'private' as Scope, base_url: '', provider_model: '', api_key: '' })

const scopes = [{ value: 'all', label: '全部' }, { value: 'private', label: '我的模型' }, { value: 'shared', label: '共享模型' }] as const
const scope = ref<'all' | Scope>('all')
const search = ref('')
const term = computed(() => search.value.trim().toLowerCase())
const grouped = computed(() => {
  const groups = new Map<string, Model[]>()
  for (const model of rows.value ?? []) {
    if (scope.value !== 'all' && model.scope !== scope.value) continue
    if (![model.name, model.provider_model, model.base_url, names[model.kind]].some(value => value.toLowerCase().includes(term.value))) continue
    const group = groups.get(model.base_url)
    if (group) group.push(model)
    else groups.set(model.base_url, [model])
  }
  return Array.from(groups).sort(([left], [right]) => left.localeCompare(right))
})
function connection(endpoint: Endpoint) {
  return endpoint.use_proxy ? '公网可走平台代理' : '直连'
}
const visibleEndpoints = computed(() => endpoints.value.filter(endpoint =>
  [endpoint.base_url, sourceName[endpoint.source], connection(endpoint)].some(value => value.toLowerCase().includes(term.value))))
function serviceName(url: string) {
  try { return new URL(url).host } catch { return url }
}
let refreshSequence = 0
function report(error: unknown) {
  const e = error as ApiError
  if (e.status === 401) emit('ended', '登录已过期，请重新登录。')
  const messages: Record<string, string> = {
    MODEL_AUTH_FAILED: '服务拒绝了访问凭据，请核对该模型使用的 API 密钥。',
    MODEL_REQUEST_FAILED: '服务拒绝了请求，请核对服务模型标识和类型。',
    MODEL_RESPONSE_INVALID: '服务响应格式异常，请核对所选模型的接口类型。',
    MODEL_UNREACHABLE: '连接模型服务超时或失败，请稍后重试。',
    MODEL_CREDENTIAL_UNAVAILABLE: '平台模型凭据不可用，请联系管理员。',
  }
  return messages[e.code] || e.message
}
async function refresh() {
  const seq = ++refreshSequence
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<{ items: Model[]; base_urls: string[]; endpoints: Endpoint[] }>('/models', 'GET', undefined, props.token)
    if (seq !== refreshSequence) return
    rows.value = data.items
    bases.value = data.base_urls
    endpoints.value = data.endpoints
  } catch (error) { if (seq === refreshSequence) loadError.value = report(error) }
  finally { if (seq === refreshSequence) loading.value = false }
}
function openEndpoints() {
  endpointUrl.value = endpointError.value = feedback.value = ''
  endpointProxy.value = false
  managing.value = true
}
async function addEndpoint() {
  if (busy.value) return
  const token = props.token
  busy.value = true
  endpointError.value = ''
  try {
    const body = { base_url: endpointUrl.value.trim(), use_proxy: endpointProxy.value }
    const added = await request<Endpoint>('/models/endpoints', 'POST', body, token)
    if (token !== props.token) return
    endpoints.value.push(added)
    bases.value.push(added.base_url)
    endpointUrl.value = ''
    endpointProxy.value = false
    managing.value = false
    search.value = ''
    feedback.value = '已添加服务端点「' + added.base_url + '」。'
  } catch (error) { if (token === props.token) endpointError.value = report(error) }
  finally { if (token === props.token) busy.value = false }
}
function openRegistration() {
  Object.assign(draft.value, { name: '', kind: 'llm', scope: 'private', base_url: bases.value[0], provider_model: '', api_key: '' })
  modelNameError.value = formError.value = feedback.value = ''
  creating.value = true
}
async function register() {
  if (busy.value) return
  const token = props.token
  busy.value = true
  formError.value = modelNameError.value = ''
  try {
    const model = await request<Model>('/models', 'POST', draft.value, token)
    if (token !== props.token) return
    draft.value.api_key = ''
    creating.value = false
    search.value = ''
    scope.value = 'all'
    feedback.value = '已注册模型「' + model.name + '」。'
    await refresh()
  } catch (error) {
    if (token !== props.token) return
    if ((error as ApiError).field === 'name') modelNameError.value = report(error)
    else formError.value = report(error)
  } finally { if (token === props.token) busy.value = false }
}
function openTest(model: Model) {
  selection.value = model
  formError.value = feedback.value = content.value = ''
  result.value = undefined
  testing.value = true
}
async function run() {
  if (!selection.value || busy.value) return
  const token = props.token
  busy.value = true
  formError.value = ''
  result.value = undefined
  try {
    const output = await request<Result>('/models/' + selection.value.id + '/test', 'POST', { text: content.value }, token)
    if (token === props.token) result.value = output
  } catch (error) { if (token === props.token) formError.value = report(error) }
  finally { if (token === props.token) busy.value = false }
}
watch(() => props.token, () => {
  rows.value = undefined
  bases.value = []
  endpoints.value = []
  busy.value = creating.value = managing.value = testing.value = false
  selection.value = result.value = undefined
  content.value = ''
  draft.value.api_key = feedback.value = search.value = ''
  scope.value = 'all'
  void refresh()
}, { immediate: true })
watch(() => props.view, () => {
  search.value = feedback.value = ''
  managing.value = creating.value = testing.value = false
})
</script>

<template>
  <section class="registry" aria-labelledby="registry-title">
    <header class="registry-head">
      <div><h1 id="registry-title">{{ view === 'models' ? '模型目录' : '服务端点' }}</h1>
        <p>{{ view === 'models' ? '按服务地址查看、注册和测试大语言模型及嵌入模型。' : '查看平台允许注册模型的服务地址及连接方式。' }}</p>
      </div>
      <ElButton v-if="view === 'models'" type="primary" :disabled="!bases.length || loading" @click="openRegistration">注册模型</ElButton>
      <ElButton v-else-if="admin" type="primary" :disabled="loading" @click="openEndpoints">添加服务端点</ElButton>
    </header>
    <div class="registry-toolbar">
      <div v-if="view === 'models'" class="registry-filters" role="group" aria-label="筛选模型范围">
        <button v-for="option in scopes" :key="option.value" type="button" :aria-pressed="scope === option.value" @click="scope = option.value">{{ option.label }}</button>
      </div>
      <input v-model="search" type="search" :aria-label="view === 'models' ? '搜索模型或服务' : '搜索服务端点'"
        :placeholder="view === 'models' ? '搜索模型名称、标识或服务地址' : '搜索服务地址、来源或连接方式'">
      <button type="button" class="text-button" :disabled="loading" @click="refresh">刷新</button>
    </div>
    <p v-if="feedback" role="status" class="notice">{{ feedback }}</p>
    <p v-if="loadError" role="alert" class="notice negative">{{ loadError }} <button type="button" class="text-button" @click="refresh">重试</button></p>
    <p v-if="loading && !rows" role="status" class="directory-empty">正在加载…</p>
    <template v-else-if="rows && view === 'models'">
      <p v-if="!grouped.length" class="directory-empty">{{ search || scope !== 'all' ? '没有匹配的模型。' : '还没有可用模型。' }}</p>
      <section v-for="[base, models] in grouped" :key="base" class="registry-group">
        <header><h3>{{ serviceName(base) }}</h3><code>{{ base }}</code></header>
        <table class="directory-table jobs-table"><caption class="sr-only">{{ base }} 的模型</caption>
          <thead><tr><th scope="col">模型名称</th><th scope="col">服务模型标识</th><th scope="col">类型</th><th scope="col">可见范围</th><th scope="col">操作</th></tr></thead>
          <tbody><tr v-for="model in models" :key="model.id"><td data-label="模型名称"><strong>{{ model.name }}</strong></td>
            <td data-label="服务模型标识"><code>{{ model.provider_model }}</code></td><td data-label="类型">{{ names[model.kind] }}</td>
            <td data-label="可见范围">{{ model.scope === 'shared' ? '平台共享' : '仅自己' }}</td>
            <td data-label="操作"><button type="button" class="text-button" :aria-label="'测试模型 ' + model.name" @click="openTest(model)">测试模型</button></td>
          </tr></tbody>
        </table>
      </section>
    </template>
    <template v-else-if="rows">
      <p v-if="!visibleEndpoints.length" class="directory-empty">{{ search ? '没有匹配的端点。' : '还没有可信服务端点。' }}</p>
      <table v-else class="directory-table jobs-table"><caption class="sr-only">可信服务端点</caption>
        <thead><tr><th scope="col">服务地址</th><th scope="col">来源</th><th scope="col">连接方式</th></tr></thead>
        <tbody><tr v-for="endpoint in visibleEndpoints" :key="endpoint.base_url">
          <td data-label="服务地址"><code>{{ endpoint.base_url }}</code></td><td data-label="来源">{{ sourceName[endpoint.source] }}</td>
          <td data-label="连接方式">{{ connection(endpoint) }}</td>
        </tr></tbody>
      </table>
    </template>
  </section>
  <ElDialog v-model="managing" title="添加服务端点" width="min(540px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <form class="registry-form" @submit.prevent="addEndpoint">
      <Field v-model="endpointUrl" name="model-endpoint-url" type="url" label="新服务地址" placeholder="http://model-host:8000/v1"
        hint="填写 OpenAI 兼容服务的基础地址。添加后，所有平台用户都可以向此服务发送模型请求。"
        autocomplete="off" :maxlength="512" :disabled="busy" :error="endpointError" required @update:model-value="endpointError=''" />
      <label class="registry-proxy"><input v-model="endpointProxy" type="checkbox" :disabled="busy" /> 公网服务可使用平台代理，本地及内网服务直连</label>
      <div class="registry-actions"><ElButton :disabled="busy" @click="managing=false">取消</ElButton>
        <ElButton native-type="submit" type="primary" :disabled="!endpointUrl.trim()" :loading="busy">添加地址</ElButton></div>
    </form>
  </ElDialog>
  <ElDialog v-model="creating" title="注册模型" width="min(540px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @closed="draft.api_key=''">
    <form class="registry-form" @submit.prevent="register">
      <Field v-model="draft.name" name="model-name" label="模型名称" :maxlength="80" required :disabled="busy" :error="modelNameError" @update:model-value="modelNameError=''" />
      <div class="field dialog-fields"><label for="model-kind">模型类型</label><select id="model-kind" v-model="draft.kind" :disabled="busy"><option value="llm">大语言模型</option><option value="embedding">嵌入模型</option></select></div>
      <div class="field dialog-fields"><label for="model-scope">可见范围</label><select id="model-scope" v-model="draft.scope" :disabled="busy || !admin"><option value="private">仅自己</option><option v-if="admin" value="shared">平台共享</option></select></div>
      <div class="field dialog-fields"><label for="model-base">服务地址</label><select id="model-base" v-model="draft.base_url" :disabled="busy" aria-describedby="model-base-hint"><option v-for="base in bases" :key="base">{{ base }}</option></select><small id="model-base-hint">其他服务地址可由平台管理员配置。</small></div>
      <Field v-model="draft.provider_model" name="provider-model" label="服务模型标识" hint="填写服务商提供的模型 ID。" :maxlength="160" required :disabled="busy" />
      <Field v-model="draft.api_key" name="model-api-key" label="API 密钥" type="password" autocomplete="new-password" hint="服务无需验证时可留空。" :maxlength="2048" :disabled="busy" />
      <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
      <div class="registry-actions"><ElButton :disabled="busy" @click="creating=false">取消</ElButton><ElButton native-type="submit" type="primary" :loading="busy">注册模型</ElButton></div>
    </form>
  </ElDialog>
  <ElDialog v-model="testing" :title="'测试模型 · ' + (selection?.name || '')" width="min(540px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <form class="registry-form" @submit.prevent="run">
      <div class="field"><label for="model-test-input">{{ selection?.kind === 'llm' ? '对话内容' : '待嵌入文本' }}</label>
        <textarea id="model-test-input" v-model="content" rows="4" maxlength="4000" required :disabled="busy" aria-describedby="model-test-provider"></textarea>
        <small id="model-test-provider">文本将发送至 {{ selection?.base_url }}</small>
      </div>
      <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
      <div v-if="result" class="registry-result" role="status">
        <strong>{{ result.kind === 'llm' ? '模型回复' : '嵌入结果' }}</strong>
        <p v-if="result.kind === 'llm'">{{ result.text }}</p>
        <template v-else><p>向量维度 {{ result.dimension }}</p><p>前 {{ result.preview.length }} 个分量</p><code>{{ result.preview.map(x => x.toFixed(5)).join(', ') }}</code></template>
      </div>
      <div class="registry-actions"><ElButton :disabled="busy" @click="testing=false">关闭</ElButton><ElButton native-type="submit" type="primary" :loading="busy" :disabled="!content.trim()">运行测试</ElButton></div>
    </form>
  </ElDialog>
</template>
<style scoped>
.registry { min-width: 0; color: var(--ink); }
.registry-head, .registry-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.registry-head { justify-content: space-between; }
.registry-head h1 { margin: 0; }
.registry-head p { margin: 6px 0 0; color: var(--muted); font-size: .9rem; }
.registry-toolbar { margin-top: 16px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.registry-toolbar input { box-sizing: border-box; width: min(100%, 280px); min-height: 38px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 6px; font: inherit; }
.registry-filters { display: flex; flex-wrap: wrap; gap: 4px; margin-right: auto; }
.registry-filters button { border: 1px solid transparent; border-radius: 6px; padding: 8px 12px; background: transparent; color: var(--muted); }
.registry-filters button[aria-pressed=true] { border-color: var(--line); background: #edf5ff; color: var(--link); font-weight: 650; }
.registry-group { min-width: 0; margin: 20px 0; }
.registry-group header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 12px; }
.registry-group h3 { margin: 0; font-size: 1.02rem; overflow-wrap: anywhere; }
.registry code { font-size: .85rem; overflow-wrap: anywhere; }
.registry-group header code { color: var(--muted); }
@media (max-width: 600px) { .registry-filters { flex-basis: 100%; } .registry-toolbar input { flex: 1; min-width: 0; } }
.registry-proxy { display: flex; align-items: center; gap: 8px; line-height: 1.5; }
.registry-form { display: grid; gap: 16px; }
.registry-form .dialog-fields { gap: 6px; }
.registry-form textarea { box-sizing: border-box; width: 100%; padding: 10px 12px; resize: vertical; color: var(--ink); font: inherit; line-height: 1.6; border: 1px solid var(--line); border-radius: 8px; }
.registry-actions { display: flex; justify-content: flex-end; align-items: center; }
.registry-result { padding: 12px 16px; border-left: 3px solid var(--blue); overflow-wrap: anywhere; white-space: pre-wrap; }
.registry-result p { margin: 6px 0; }
.jobs-table td, .registry-form small { overflow-wrap: anywhere; }
</style>
