<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ApiError, newKey, request } from './api'
import { appKindName, type AgentApp } from './agentApps'
import { moment } from './dateFormat'
import { agentHome, newAgentApp } from './navigation'

const props = defineProps<{ token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const rows = ref<AgentApp[]>()
const loading = ref(false)
const copying = ref('')
const error = ref('')
const copyKeys = new Map<string, string>()
const editUrl = (id: string) => '/' + agentHome + '/apps/' + encodeURIComponent(id)

function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
  else error.value = problem.message
}
async function refresh() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await request<{ items: AgentApp[] }>('/agent-apps', 'GET', undefined, props.token)
    rows.value = data.items
  } catch (e) { report(e) }
  finally { loading.value = false }
}
async function copy(app: AgentApp) {
  if (copying.value) return
  copying.value = app.id
  error.value = ''
  const key = copyKeys.get(app.id) ?? newKey()
  copyKeys.set(app.id, key)
  try {
    const result = await request<AgentApp>('/agent-apps/' + app.id + '/copy', 'POST', {}, props.token, { 'Idempotency-Key': key })
    copyKeys.delete(app.id)
    location.assign(editUrl(result.id))
  } catch (e) { report(e) }
  finally { copying.value = '' }
}
function restore(event: PageTransitionEvent) { if (event.persisted) refresh() }
onMounted(() => { refresh(); window.addEventListener('pageshow', restore) })
onBeforeUnmount(() => window.removeEventListener('pageshow', restore))
</script>
<template>
  <header class="directory-title"><div>
    <h1>我的应用</h1>
    <p class="lead">在这里创建和编辑 Agent 与工作流。草稿仅自己可见。</p>
  </div>
    <a class="el-button el-button--primary" :href="'/'+newAgentApp">新建应用</a>
  </header>
  <section class="details-card compute-card">
    <div class="job-heading"><h2>应用草稿<span v-if="rows" class="app-count">（{{ rows.length }}）</span></h2>
      <button type="button" class="text-button" :disabled="loading || !!copying" @click="refresh">刷新列表</button>
    </div>
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <p v-if="loading && !rows" class="directory-empty" role="status">正在加载应用…</p>
    <div v-else-if="rows && !rows.length" class="jobs-empty"><strong>还没有应用草稿</strong><br>选择「新建应用」创建第一个 Agent 或工作流。</div>
    <table v-else-if="rows?.length" class="directory-table jobs-table">
      <caption class="sr-only">我的应用草稿</caption>
      <thead><tr><th scope="col">应用名称</th><th scope="col">类型</th><th scope="col">状态</th><th scope="col">最近编辑</th><th scope="col">操作</th></tr></thead>
      <tbody><tr v-for="app in rows" :key="app.id">
        <td data-label="应用名称"><div class="name-cell">
          <a class="table-link" :href="editUrl(app.id)">{{ app.name }}</a><small v-if="app.description" class="app-summary">{{ app.description }}</small>
        </div></td>
        <td data-label="类型">{{ appKindName[app.kind] }}</td>
        <td data-label="状态"><span class="job-state">私有草稿</span></td>
        <td data-label="最近编辑"><time :datetime="app.updated_at">{{ moment(app.updated_at) }}</time></td>
        <td data-label="操作"><button class="text-button" type="button" :disabled="!!copying" :aria-label="'复制应用 '+app.name" @click="copy(app)">{{ copying === app.id ? '正在复制…' : '复制应用' }}</button></td>
      </tr></tbody>
    </table>
  </section>
</template>
<style scoped>
.app-count { color: var(--muted); font-size: .9rem; font-weight: 500; }
.app-summary { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; max-width: 36ch; }
.directory-title > a { text-decoration: none; }
</style>
