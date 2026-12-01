<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'

interface Schema { properties: Record<string, {description?: string; default?: unknown}>; required: string[] }
interface Source { id: string; name: string; description: string; revision: number; valid: boolean; issue: string | null; input_schema: Schema }
interface Published { id: string; app_id: string; name: string; workflow_name: string; description: string; revision: number; graph_revision: number; current_graph_revision: number; input_schema: Schema }

const props = defineProps<{ token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const path = '/workflow-tools'
const list = ref<Published[]>([]), sources = ref<Source[]>([])
const search = ref(''), message = ref(''), error = ref(''), formError = ref('')
const loading = ref(false), loadingSources = ref(false), busy = ref(false)
const dialog = ref<'create' | 'update' | 'inputs' | 'remove' | null>(null)
const selected = ref<Published>()
const form = ref({ app: '', name: '', description: '' })
const current = computed(() => sources.value.find(s => s.id === form.value.app))
const schema = computed(() => dialog.value === 'inputs' ? selected.value?.input_schema : current.value?.input_schema)
const matches = computed(() => {
  const term = search.value.trim().toLowerCase()
  return list.value.filter(w => [w.name, w.workflow_name, w.description].some(t => t.toLowerCase().includes(term)))
})
const opened = computed({ get: () => dialog.value !== null, set: value => { if (!value) dialog.value = null } })
const title = computed(() => ({ create: '发布工作流工具', update: '更新发布版本', inputs: '查看输入参数', remove: '移除工作流工具' })[dialog.value || 'create'])
function report(reason: unknown) {
  if (reason instanceof ApiError && reason.status === 401) emit('ended', '登录已过期，请重新登录。')
  return reason instanceof Error ? reason.message : '操作失败，请重试。'
}
let generation = 0
async function refresh() {
  const seq = ++generation
  loading.value = true
  error.value = ''
  try {
    const result = await request<{items: Published[]}>(path, 'GET', undefined, props.token)
    if (seq === generation) list.value = result.items
  } catch (e) { if (seq === generation) error.value = report(e) }
  finally { if (seq === generation) loading.value = false }
}
function choose() {
  if (!current.value || dialog.value !== 'create') return
  form.value.name = current.value.name
  form.value.description = current.value.description
}
let sourceLoad = 0
async function loadSources() {
  const seq = ++sourceLoad
  const token = props.token
  loadingSources.value = true
  formError.value = ''
  try {
    const result = await request<{items: Source[]}>(path + '/sources', 'GET', undefined, token)
    if (token !== props.token || seq !== sourceLoad) return
    sources.value = result.items
    if (dialog.value === 'create' && !form.value.app) {
      form.value.app = result.items.find(s => s.valid)?.id || ''
      choose()
    }
  } catch (e) { if (token === props.token && seq === sourceLoad) formError.value = report(e) }
  finally { if (token === props.token && seq === sourceLoad) loadingSources.value = false }
}
function openCreate() {
  selected.value = undefined
  form.value = { app: '', name: '', description: '' }
  sources.value = []
  dialog.value = 'create'
  void loadSources()
}
defineExpose({ openCreate })
function open(row: Published, mode: 'inputs' | 'update' | 'remove') {
  selected.value = row
  dialog.value = mode
  formError.value = ''
  if (mode === 'update') {
    form.value = { app: row.app_id, name: row.name, description: row.description }
    sources.value = []
    void loadSources()
  }
}
async function submit() {
  const token = props.token
  const row = selected.value
  if (busy.value) return
  formError.value = ''
  busy.value = true
  try {
    if (dialog.value === 'remove' && row) {
      await request(path + '/' + row.id + '?revision=' + row.revision, 'DELETE', undefined, token)
      if (props.token !== token) return
      message.value = '已移除「' + row.name + '」。'
    } else {
      const source = current.value
      if (!source?.valid || !form.value.name.trim()) return
      const updating = dialog.value === 'update' && !!row
      const body = { app_id: source.id, graph_revision: source.revision, name: form.value.name.trim(), description: form.value.description.trim() }
      const result = await request<{revision: number}>(updating ? path + '/' + row!.id : path, updating ? 'PUT' : 'POST',
        updating ? { ...body, revision: row!.revision } : body, token)
      if (props.token !== token) return
      message.value = '已发布「' + body.name + '」第 ' + result.revision + ' 版。'
      search.value = ''
    }
    dialog.value = null
    await refresh()
  } catch (e) {
    if (props.token !== token) return
    formError.value = report(e)
    if (e instanceof ApiError && [404, 409].includes(e.status)) await refresh()
  } finally { if (props.token === token) busy.value = false }
}
watch(() => props.token, () => {
  sourceLoad++; sources.value = []; list.value = []; dialog.value = null
  search.value = message.value = error.value = ''; busy.value = loadingSources.value = false
  void refresh()
}, { immediate: true })
</script>

<template>
  <section class="wft" aria-labelledby="wf-tools-title">
    <header class="wft-head"><div><h1 id="wf-tools-title">工作流工具</h1>
      <p>把已保存的工作流发布为个人工具，供 Agent 和其他工作流调用。</p></div>
      <ElButton type="primary" @click="openCreate">发布工作流工具</ElButton></header>
    <div class="wft-search"><input v-model="search" type="search" aria-label="搜索工作流工具" placeholder="搜索工具或源工作流"></div>
    <p v-if="error" class="notice negative" role="alert">{{ error }} <button class="text-button" @click="refresh">重新加载</button></p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="loading && !list.length" class="directory-empty" role="status">正在加载工作流工具…</p>
    <p v-else-if="!error && !matches.length" class="directory-empty">{{ search ? '没有匹配的工作流工具。' : '暂无已发布的工作流工具。' }}</p>
    <table v-if="matches.length" class="directory-table jobs-table"><caption class="sr-only">本人发布的工作流工具</caption>
      <thead><tr><th scope="col">工具名称</th><th scope="col">源工作流</th><th scope="col">发布版本</th><th scope="col">操作</th></tr></thead>
      <tbody><tr v-for="row in matches" :key="row.id">
        <td data-label="工具名称"><div class="name-cell"><strong>{{ row.name }}</strong><small v-if="row.description">{{ row.description }}</small></div></td>
        <td data-label="源工作流"><div class="name-cell"><span>{{ row.workflow_name }}</span><small>已发布画布修订 {{ row.graph_revision }}</small></div></td>
        <td data-label="发布版本"><div class="name-cell"><span>第 {{ row.revision }} 版</span><small v-if="row.current_graph_revision !== row.graph_revision">源画布已更新至修订 {{ row.current_graph_revision }}</small></div></td>
        <td data-label="操作"><div class="wft-actions">
          <button class="text-button" @click="open(row,'inputs')">查看输入参数</button>
          <button class="text-button" @click="open(row,'update')">更新版本</button>
          <button class="text-button" @click="open(row,'remove')">移除</button>
        </div></td>
      </tr></tbody>
    </table>
  </section>
  <ElDialog v-model="opened" :title="title" width="min(580px, 94vw)" align-center destroy-on-close
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <form v-if="dialog==='create' || dialog==='update'" id="workflow-publish-form" class="wft-form" @submit.prevent="submit">
      <label v-if="dialog==='create'">源工作流<select v-model="form.app" :disabled="busy || loadingSources" @change="choose">
        <option disabled value="">选择工作流</option>
        <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name }} · 修订 {{ s.revision }}{{ s.valid ? '' : ' · 待完善' }}</option>
      </select></label>
      <p v-else>{{ selected?.workflow_name }} · 当前发布第 {{ selected?.revision }} 版</p>
      <p v-if="loadingSources" class="subtle" role="status">正在检查已保存的画布…</p>
      <p v-else-if="!sources.length && !formError" class="subtle">请先在工作流工作台创建并保存画布。</p>
      <p v-if="current && !current.valid" class="notice negative" role="alert">{{ current.issue }}</p>
      <p v-if="current?.valid" class="subtle">将固定画布修订 {{ current.revision }}。之后编辑源画布，需要再次发布才会更新工具。</p>
      <label>工具名称<input v-model="form.name" required maxlength="80" :disabled="busy"></label>
      <label>用途说明<textarea v-model="form.description" rows="2" maxlength="1000" :disabled="busy" placeholder="说明 Agent 应在什么情况下使用这个工具"></textarea></label>
    </form>
    <div v-if="dialog==='inputs' || ((dialog==='create' || dialog==='update') && current?.valid)" class="wft-inputs">
      <h3>{{ dialog==='inputs' ? selected?.name : '输入参数' }}</h3>
      <dl v-if="schema && Object.keys(schema.properties).length">
        <div v-for="(field,key) in schema.properties" :key="key"><dt><code>{{ key }}</code> · {{ schema.required.includes(String(key)) ? '必填' : '可选' }}</dt>
          <dd>{{ field.description }}<template v-if="'default' in field"> · 默认值 {{ JSON.stringify(field.default) }}</template></dd></div>
      </dl><p v-else class="subtle">此工具无需输入参数。</p>
    </div>
    <p v-if="dialog==='remove'" class="dialog-copy">移除「{{ selected?.name }}」后，已绑定的 Agent 会解除绑定，其他工作流中的对应工具节点将需要重新选择工具。源工作流仍可编辑。</p>
    <p v-if="formError" class="notice negative" role="alert">{{ formError }}</p>
    <template #footer><ElButton :disabled="busy" @click="opened=false">{{ dialog==='inputs' ? '关闭' : '取消' }}</ElButton>
      <ElButton v-if="dialog==='create' || dialog==='update'" type="primary" native-type="submit" form="workflow-publish-form"
        :loading="busy" :disabled="loadingSources || !current?.valid || !form.name.trim()">{{ dialog==='create' ? '确认发布' : '发布新版本' }}</ElButton>
      <ElButton v-if="dialog==='remove'" type="danger" :loading="busy" @click="submit">确认移除</ElButton></template>
  </ElDialog>
</template>

<style scoped>
.wft { min-width:0; color:var(--ink); }
.wft-head,.wft-actions { display:flex; align-items:center; flex-wrap:wrap; gap:12px; }
.wft-head { justify-content:space-between; }
.wft-head h1,.wft-inputs h3 { margin:0; }
.wft-head p { margin:6px 0 0; color:var(--muted); font-size:.9rem; }
.wft-search { margin:16px 0; }
.wft-search input,.wft-form input,.wft-form select,.wft-form textarea { box-sizing:border-box; width:100%; min-height:38px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; background:white; color:var(--ink); font:inherit; }
.wft-search input { width:min(330px,100%); }
.wft-form,.wft-form label { display:grid; gap:8px; }
.wft-form { gap:14px; }
.wft-form p { margin:0; }
.wft-inputs { margin-top:16px; }
.wft-inputs h3 { font-size:1rem; }
.wft-inputs dl { max-height:35vh; overflow:auto; }
.wft-inputs dl div { padding:8px 0; border-bottom:1px solid var(--line); overflow-wrap:anywhere; }
.wft-inputs dd { margin:4px 0 0; color:var(--muted); }
</style>
