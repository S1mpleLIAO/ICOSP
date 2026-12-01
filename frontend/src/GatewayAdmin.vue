<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import Field from './Field.vue'
import { ApiError, request } from './api'
import type { GatewayConfig } from './gateway'

const props = defineProps<{ token: string }>()
const emit = defineEmits<{ ended: [message: string]; denied: [] }>()
type Grant = { username: string; enabled: boolean }
type Change = { kind: 'endpoint' | 'grant'; id: string; name: string; enabled: boolean }
const config = ref<GatewayConfig>()
const grants = ref<Grant[]>([])
const limit = ref<number | string>('')
const username = ref('')
const limitInput = ref<HTMLInputElement>()
const limitError = ref('')
const usernameError = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const pending = ref<Change>()
function report(cause: unknown) {
  const e = cause as ApiError
  if (e.status === 401) emit('ended','登录已过期，请重新登录。')
  else if (e.status === 403) emit('denied')
  else error.value = e.message
}
async function refresh() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const [settings, users] = await Promise.all([
      request<GatewayConfig>('/gateway/config','GET',undefined,props.token),
      request<{items: Grant[]}>('/gateway/grants','GET',undefined,props.token),
    ])
    config.value = settings
    limit.value = settings.limit_per_minute
    grants.value = users.items
    limitError.value = ''
  } catch (e) { report(e) }
  finally { loading.value = false }
}
async function save(path: string, method: string, body: object, message: string) {
  if (saving.value || loading.value) return
  saving.value = true
  notice.value = error.value = ''
  try {
    await request(path,method,body,props.token)
    pending.value = undefined
    notice.value = message
    await refresh()
  } catch (e) { report(e) }
  finally { saving.value = false }
}
async function setLimit() {
  const n = Number(limit.value)
  if (!Number.isInteger(n) || n < 1 || n > 600) {
    limitError.value = '请输入 1 至 600 之间的整数。'
    limitInput.value?.focus()
    return
  }
  await save('/gateway/limit','PUT',{limit_per_minute:n},'调用上限已保存。')
}
function apply(change: Change) {
  if (change.kind === 'endpoint') {
    return save('/endpoints/'+encodeURIComponent(change.id),'PATCH',{enabled:change.enabled},change.name+(change.enabled ? '已启用。' : '已停用。'))
  }
  return save('/grants','PUT',{username:change.id,enabled:change.enabled},'已'+(change.enabled ? '开通' : '撤销')+' '+change.name+' 的调用权限。')
}
function changeAccess(change: Change) {
  error.value = notice.value = ''
  if (change.enabled) apply(change)
  else pending.value = change
}
function grant(enabled: boolean) {
  const name = username.value.trim()
  if (!/^[A-Za-z0-9_]{3,32}$/.test(name)) {
    usernameError.value = '请输入由 3 至 32 个字母、数字或下划线组成的用户名。'
    document.getElementById('gateway-username')?.focus()
    return
  }
  changeAccess({kind:'grant',id:name,name,enabled})
}
onMounted(refresh)
</script>
<template>
  <div class="job-heading"><span class="subtle">管理范围 · 智能体网关</span><ElButton :disabled="loading || saving" @click="refresh">刷新配置</ElButton></div>
  <p v-if="error && !pending" role="alert" class="notice negative">{{ error }}</p>
  <p v-if="notice" role="status" class="notice">{{ notice }}</p>
  <p v-if="!config && loading" role="status" class="details-card directory-empty">正在加载管理配置…</p>
  <template v-if="config">
    <section class="details-card compute-card"><h2>本机服务端点</h2>
      <p class="job-caption">{{ config.name }}（{{ config.target_version_id }}）使用启用的端点处理文本。</p>
      <p v-if="!config.endpoints.length" class="directory-empty">尚未配置服务端点。</p>
      <table v-else class="directory-table"><caption class="sr-only">内置端点启用状态</caption>
        <thead><tr><th>端点</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="item in config.endpoints" :key="item.id"><td data-label="端点"><div class="name-cell">{{ item.name }}<small>{{ item.id }}</small></div></td>
          <td data-label="状态"><span class="status-badge" :class="{off:!item.enabled}">{{ item.enabled ? '已启用' : '已停用' }}</span></td>
          <td data-label="操作"><button class="text-button" type="button" :disabled="loading || saving" :aria-label="(item.enabled?'停用':'启用')+item.name" @click="changeAccess({kind:'endpoint',id:item.id,name:item.name,enabled:!item.enabled})">{{ item.enabled ? '停用' : '启用' }}</button></td>
        </tr></tbody>
      </table>
    </section>
    <section class="details-card compute-card"><h2>调用频率</h2>
      <form class="gateway-settings" novalidate @submit.prevent="setLimit">
        <div class="field"><label for="gateway-limit">每个账号每分钟的调用上限</label><div class="input-wrap" :class="{invalid:limitError}">
          <input id="gateway-limit" ref="limitInput" v-model="limit" type="number" min="1" max="600" step="1" required :disabled="saving || loading" :aria-invalid="!!limitError" aria-describedby="gateway-limit-hint" @input="limitError=''"></div>
          <small id="gateway-limit-hint" :class="{'field-error':limitError}">{{ limitError || '每个自然分钟重新计数，可设置 1 至 600 次。' }}</small></div>
        <ElButton native-type="submit" :disabled="saving || loading" type="primary">保存上限</ElButton>
      </form>
    </section>
    <section class="details-card compute-card"><h2>调用授权</h2>
      <p class="job-caption">普通账号须单独开通。超级管理员通过平台角色获得调用权限。</p>
      <form class="gateway-settings" novalidate @submit.prevent="grant(true)">
        <Field v-model="username" name="gateway-username" label="用户名" required :disabled="saving || loading" :error="usernameError" @update:model-value="usernameError=''"/>
        <div class="compute-actions"><ElButton native-type="submit" type="primary" :disabled="saving || loading">开通权限</ElButton>
          <ElButton :disabled="saving || loading" @click="grant(false)">撤销权限</ElButton></div>
      </form>
      <p v-if="!grants.length" class="directory-empty">暂无单独设置的账号授权。</p>
      <table v-else class="directory-table compute-table"><caption class="sr-only">账号授权设置</caption>
        <thead><tr><th>用户名</th><th>调用权限</th><th>操作</th></tr></thead>
        <tbody><tr v-for="item in grants" :key="item.username"><td data-label="用户名">{{ item.username }}</td>
          <td data-label="权限"><span class="status-badge" :class="{off:!item.enabled}">{{ item.enabled ? '已开通' : '已撤销' }}</span></td>
          <td data-label="操作"><button class="text-button" type="button" :disabled="loading || saving" :aria-label="(item.enabled?'撤销':'开通')+item.username+'的调用权限'" @click="changeAccess({kind:'grant',id:item.username,name:item.username,enabled:!item.enabled})">{{ item.enabled ? '撤销权限' : '开通权限' }}</button></td>
        </tr></tbody>
      </table>
    </section>
  </template>
  <ElDialog :model-value="!!pending" :title="pending?.kind === 'endpoint' ? '停用端点' : '撤销调用权限'" width="min(460px,94vw)" align-center
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @update:model-value="!saving && (pending=undefined)">
    <template v-if="pending"><p class="dialog-copy">{{ pending.kind === 'endpoint' ? '停用 '+pending.name+' 后，新的调用将跳过这个端点。' : '撤销 '+pending.name+' 的单独授权后，普通账号将无法发起新的调用。' }}</p>
      <p v-if="error" role="alert" class="notice negative">{{ error }}</p></template>
    <template #footer><ElButton :disabled="saving" @click="pending=undefined">取消</ElButton><ElButton class="critical-button" type="primary" :loading="saving" @click="pending && apply(pending)">{{ pending?.kind === 'endpoint' ? '确认停用' : '确认撤销' }}</ElButton></template>
  </ElDialog>
</template>
<style scoped>
.gateway-settings { display: flex; flex-wrap: wrap; align-items: start; gap: 10px 16px; margin-top: 16px; }
.gateway-settings .field { flex: 1 1 230px; max-width: 380px; min-width: 0; }
.gateway-settings > button,.gateway-settings > .compute-actions { margin-top: 25px; }
@media(max-width:610px) {
  .gateway-settings { display: grid; }
  .gateway-settings > button,.gateway-settings > .compute-actions { margin: 0; justify-self: start; }
}
</style>
