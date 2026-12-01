<script setup lang="ts">
import { onMounted, ref } from 'vue'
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
const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const names = { llm: '大语言模型', embedding: '嵌入模型' }
const rows = ref<Model[]>()
const bases = ref<string[]>([])
const endpoints = ref<Endpoint[]>([])
const managing = ref(false)
const endpointUrl = ref('')
const endpointProxy = ref(false)
const endpointError = ref('')
const endpointFeedback = ref('')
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
  loading.value = true
  loadError.value = ''
  try {
    const data = await request<{ items: Model[]; base_urls: string[]; endpoints: Endpoint[] }>('/models', 'GET', undefined, props.token)
    rows.value = data.items
    bases.value = data.base_urls
    endpoints.value = data.endpoints
  } catch (error) { loadError.value = report(error) }
  finally { loading.value = false }
}
function openEndpoints() {
  endpointUrl.value = endpointError.value = endpointFeedback.value = ''
  endpointProxy.value = false
  managing.value = true
}
async function addEndpoint() {
  if (busy.value) return
  busy.value = true
  endpointError.value = endpointFeedback.value = ''
  try {
    const body = { base_url: endpointUrl.value.trim(), use_proxy: endpointProxy.value }
    const added = await request<Endpoint>('/models/endpoints', 'POST', body, props.token)
    endpoints.value.push(added)
    bases.value.push(added.base_url)
    endpointUrl.value = ''
    endpointProxy.value = false
    endpointFeedback.value = '已添加服务地址，平台用户现在可以选择它注册模型。'
  } catch (error) { endpointError.value = report(error) }
  finally { busy.value = false }
}
function openRegistration() {
  Object.assign(draft.value, { name: '', kind: 'llm', scope: 'private', base_url: bases.value[0], provider_model: '', api_key: '' })
  modelNameError.value = formError.value = feedback.value = ''
  creating.value = true
}
async function register() {
  if (busy.value) return
  busy.value = true
  formError.value = modelNameError.value = ''
  try {
    const model = await request<Model>('/models', 'POST', draft.value, props.token)
    draft.value.api_key = ''
    creating.value = false
    feedback.value = '已注册模型「' + model.name + '」。'
    await refresh()
  } catch (error) {
    if ((error as ApiError).field === 'name') modelNameError.value = report(error)
    else formError.value = report(error)
  } finally { busy.value = false }
}
function openTest(model: Model) {
  selection.value = model
  formError.value = feedback.value = content.value = ''
  result.value = undefined
  testing.value = true
}
async function run() {
  if (!selection.value || busy.value) return
  busy.value = true
  formError.value = ''
  result.value = undefined
  try {
    result.value = await request<Result>('/models/' + selection.value.id + '/test', 'POST', { text: content.value }, props.token)
  } catch (error) { formError.value = report(error) }
  finally { busy.value = false }
}
onMounted(refresh)
</script>

<template>
  <header class="directory-title">
    <div><h1>模型管理</h1><p class="lead">注册和测试大语言模型、嵌入模型。创建知识库时可以选择这里的嵌入模型。</p></div>
    <div class="registry-toolbar"><ElButton v-if="admin" :disabled="loading || !rows" @click="openEndpoints">管理服务地址</ElButton>
      <ElButton type="primary" :disabled="!bases.length || loading" @click="openRegistration">注册模型</ElButton></div>
  </header>
  <section class="details-card compute-card">
    <div class="job-heading"><h2>可用模型</h2><ElButton :loading="loading" @click="refresh">刷新列表</ElButton></div>
    <p v-if="feedback" role="status" class="notice">{{ feedback }}</p>
    <p v-if="loadError" role="alert" class="notice negative">{{ loadError }}</p>
    <p v-if="loading && !rows" role="status" class="directory-empty">正在加载模型…</p>
    <p v-else-if="rows && !rows.length" class="directory-empty">还没有可用模型。</p>
    <table v-if="rows?.length" class="directory-table jobs-table">
      <caption class="sr-only">可用模型列表</caption>
      <thead><tr><th scope="col">模型名称</th><th scope="col">类型</th><th scope="col">可见范围</th><th scope="col">服务地址</th><th scope="col">操作</th></tr></thead>
      <tbody><tr v-for="model in rows" :key="model.id">
        <td data-label="模型名称"><div class="name-cell"><strong>{{ model.name }}</strong><small v-if="model.provider_model !== model.name">{{ model.provider_model }}</small></div></td>
        <td data-label="类型">{{ names[model.kind] }}</td><td data-label="可见范围">{{ model.scope === 'shared' ? '平台共享' : '仅自己' }}</td>
        <td data-label="服务地址">{{ model.base_url }}</td>
        <td data-label="操作"><button type="button" class="text-button" :aria-label="'测试模型 ' + model.name" @click="openTest(model)">测试模型</button></td>
      </tr></tbody>
    </table>
  </section>
  <ElDialog v-model="managing" title="管理可信服务地址" width="min(600px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <ul class="registry-endpoints">
      <li v-for="endpoint in endpoints" :key="endpoint.base_url"><strong>{{ endpoint.base_url }}</strong>
        <small>{{ sourceName[endpoint.source] }} · {{ endpoint.use_proxy ? '公网可走平台代理' : '直连' }}</small></li>
    </ul>
    <form class="registry-form" @submit.prevent="addEndpoint">
      <Field v-model="endpointUrl" name="model-endpoint-url" type="url" label="新服务地址" placeholder="http://model-host:8000/v1"
        hint="填写 OpenAI 兼容服务的基础地址。添加后，所有平台用户都可以向此服务发送模型请求。"
        autocomplete="off" :maxlength="512" :disabled="busy" :error="endpointError" required @update:model-value="endpointError=''" />
      <label class="registry-proxy"><input v-model="endpointProxy" type="checkbox" :disabled="busy" /> 公网服务可使用平台代理，本地及内网服务直连</label>
      <p v-if="endpointFeedback" class="notice" role="status">{{ endpointFeedback }}</p>
      <div class="registry-actions"><ElButton :disabled="busy" @click="managing=false">关闭</ElButton>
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
.registry-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.registry-toolbar :deep(.el-button) { margin: 0; }
.registry-endpoints { list-style: none; padding: 0; margin: 0 0 20px; }
.registry-endpoints li { display: grid; gap: 4px; padding: 8px 0; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
.registry-endpoints small { color: var(--muted); }
.registry-proxy { display: flex; align-items: center; gap: 8px; line-height: 1.5; }
.registry-form { display: grid; gap: 16px; }
.registry-form .dialog-fields { gap: 6px; }
.registry-form textarea { box-sizing: border-box; width: 100%; padding: 10px 12px; resize: vertical; color: var(--ink); font: inherit; line-height: 1.6; border: 1px solid var(--line); border-radius: 8px; }
.registry-actions { display: flex; justify-content: flex-end; align-items: center; }
.registry-result { padding: 12px 16px; border-left: 3px solid var(--blue); overflow-wrap: anywhere; white-space: pre-wrap; }
.registry-result p { margin: 6px 0; }
.jobs-table td, .registry-form small { overflow-wrap: anywhere; }
</style>
