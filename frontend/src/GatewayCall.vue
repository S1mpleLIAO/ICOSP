<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, newKey, request } from './api'
import { gatewayErrors, type GatewayConfig, type Preview } from './gateway'

const props = defineProps<{ token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const config = ref<GatewayConfig>()
const draft = ref('')
const field = ref<HTMLTextAreaElement>()
const fieldError = ref('')
const preview = ref<Preview>()
const loadError = ref('')
const callError = ref('')
const loading = ref(false)
const sending = ref(false)
let pending: { payload: string; key: string } | undefined
const blocked = computed(() => {
  if (!config.value) return ''
  if (!config.value.can_invoke) return gatewayErrors.FORBIDDEN
  if (!config.value.endpoints.some(item => item.enabled)) return gatewayErrors.NO_ENDPOINT_AVAILABLE
  return ''
})
function report(error: unknown) {
  const e = error as ApiError
  if (e.status === 401) emit('ended','登录已过期，请重新登录。')
  return gatewayErrors[e.code] || e.message
}
async function refresh() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try { config.value = await request<GatewayConfig>('/gateway/config','GET',undefined,props.token) }
  catch (error) { loadError.value = report(error) }
  finally { loading.value = false }
}
async function invoke() {
  if (!config.value || blocked.value || sending.value || loading.value) return
  const text = draft.value
  if (!text.trim() || Array.from(text).length > 4000) {
    fieldError.value = '请输入 1 至 4000 个字符，内容须包含非空白字符。'
    field.value?.focus()
    return
  }
  const body = { target_kind: 'model', target_version_id: config.value.target_version_id, input: { text } }
  const payload = JSON.stringify(body)
  if (pending?.payload !== payload) pending = { payload, key: newKey() }
  sending.value = true
  fieldError.value = callError.value = ''
  preview.value = undefined
  try {
    preview.value = await request<Preview>('/invocations','POST',body,props.token,{'X-Request-Key':pending.key})
    pending = undefined
  } catch (error) {
    const e = error as ApiError
    callError.value = report(e)
    if (e.status > 0 && (e.status < 500 || e.code === 'NO_ENDPOINT_AVAILABLE')) pending = undefined
    if (e.code === 'FORBIDDEN' || e.code === 'NO_ENDPOINT_AVAILABLE') await refresh()
  } finally { sending.value = false }
}
onMounted(refresh)
</script>
<template>
  <p v-if="loadError" class="notice negative" role="alert">{{ loadError }} <button type="button" class="text-button" @click="refresh">重试</button></p>
  <p v-if="loading && !config" class="details-card directory-empty" role="status">正在加载网关配置…</p>
  <section v-if="config" class="details-card compute-card"><div class="job-heading"><h2>{{ config.name }}</h2>
    <ElButton :disabled="loading || sending" @click="refresh">刷新配置</ElButton></div>
    <p class="job-caption">{{ config.target_version_id }} · 本机确定性处理 · 每个账号每分钟可调用 {{ config.limit_per_minute }} 次</p>
    <form class="gateway-form" novalidate @submit.prevent="invoke">
      <div class="field"><label for="gateway-text">输入文本</label>
        <textarea class="resize-none" id="gateway-text" ref="field" v-model="draft" rows="6" required :disabled="sending" :aria-invalid="!!fieldError"
          :aria-describedby="fieldError ? 'gateway-error' : 'gateway-hint'" placeholder="输入需要统计的文本" @input="fieldError=''"></textarea>
        <small v-if="fieldError" id="gateway-error" class="field-error" role="alert">{{ fieldError }}</small>
        <small v-else id="gateway-hint">{{ Array.from(draft).length }} / 4000 个字符</small>
      </div>
      <p v-if="blocked" class="notice" role="status">{{ blocked }}</p>
      <p v-if="callError && callError !== blocked" class="notice negative" role="alert">{{ callError }}</p>
      <ElButton type="primary" native-type="submit" :disabled="!!blocked || loading" :loading="sending">调用文本预览</ElButton>
    </form>
  </section>
  <section v-if="preview" class="details-card compute-card" aria-live="polite"><h2>调用结果</h2>
    <p class="gateway-output">{{ preview.result.text }}</p>
    <dl class="job-metadata"><div><dt>调用编号</dt><dd>{{ preview.call_id }}</dd></div><div><dt>路由端点</dt><dd>{{ preview.endpoint_id }}</dd></div><div><dt>耗时</dt><dd>{{ preview.elapsed_ms }} ms</dd></div></dl>
  </section>
</template>
<style scoped>
.gateway-form { display: grid; gap: 16px; }
.gateway-form > button { justify-self: start; }
.gateway-form textarea { width: 100%; box-sizing: border-box; min-height: 110px; resize: none; field-sizing: content; max-height: 22rem; border: 1px solid var(--line); border-radius: 8px; padding: 12px; background: white; font: inherit; line-height: 1.6; color: var(--ink); }
.gateway-form textarea[aria-invalid=true] { border-color: var(--danger, #a83939); }
.gateway-output { border-left: 3px solid var(--blue); padding: 12px 14px; background: #eef6ff; color: var(--ink); white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.65; }
</style>
