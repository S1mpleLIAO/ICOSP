<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { newKey, request, type ApiError } from './api'
import { basesPath, type Upload } from './knowledge'

const props = defineProps<{ token: string; restored: Upload[] }>()
const emit = defineEmits<{ change: [uploads: Upload[], ready: boolean]; ended: [message: string] }>()
interface Row { key: string; file?: File; upload?: Upload; error: string; busy: boolean }
const rows = ref<Row[]>(props.restored.map(upload => ({ key:upload.id, upload, error:'', busy:false })))
const feedback = ref('')
const dragging = ref(false)
const statusLabel = { ready: '已解析', queued: '等待解析', parsing: '解析中', failed: '解析失败' }
let active = true
let timer: ReturnType<typeof setTimeout> | undefined
const input = ref<HTMLInputElement>()
function changed() {
  const uploads = rows.value.flatMap(row => row.upload ? [row.upload] : [])
  emit('change', uploads, !!rows.value.length && rows.value.every(row => row.upload?.status === 'ready' && !row.error))
}
async function update(row: Row) {
  if (row.busy) return
  row.busy = true
  row.error = ''
  try {
    if (!row.upload && row.file) {
      const body = new FormData()
      body.append('file', row.file)
      row.upload = await request<Upload>(basesPath+'/uploads','POST',body,props.token)
    } else if (row.upload) {
      const retry = row.upload.status === 'failed'
      row.upload = await request<Upload>(basesPath+'/uploads/'+row.upload.id+(retry ? '/retry' : ''),retry ? 'POST' : 'GET',retry ? {} : undefined,props.token)
    }
  } catch (e) {
    const problem = e as ApiError
    if (active && problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else row.error = problem.message
  } finally { row.busy = false; if (active) changed() }
}
function pick(files: FileList | null) {
  if (!files?.length) return
  const rejected: string[] = []
  for (const file of Array.from(files)) {
    if (rows.value.some(row => row.file?.name === file.name && row.file.size === file.size && row.file.lastModified === file.lastModified)) continue
    if (rows.value.length >= 20 || !/\.(pdf|docx|txt|md)$/i.test(file.name) || !file.size || file.size > 20 * 1024 * 1024) {
      rejected.push(file.name)
      continue
    }
    rows.value.push({key:newKey(),file,error:'',busy:false})
    void update(rows.value[rows.value.length - 1])
  }
  changed()
  feedback.value = rejected.length ? '以下文件超出数量、大小或格式限制：' + rejected.join('、') : ''
  if (input.value) input.value.value = ''
}
async function poll() {
  if (!document.hidden) await Promise.all(rows.value.filter(row => !row.error && row.upload && ['queued','parsing'].includes(row.upload.status)).map(update))
  if (active) timer = setTimeout(poll,1500)
}
function remove(key: string) {
  rows.value = rows.value.filter(row => row.key !== key)
  changed()
}
timer = setTimeout(poll,1500)
onBeforeUnmount(() => { active = false; clearTimeout(timer) })
</script>
<template>
  <div class="kb-form">
    <div class="kb-drop" :class="{dragging}" @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="dragging = false; pick($event.dataTransfer?.files ?? null)">
      <strong>将文档拖到这里，或选择本地文件</strong>
      <p class="kb-muted">PDF、DOCX、TXT、Markdown，每个文件最多 20 MiB，一次最多 20 个。</p>
      <label class="kb-file-button">选择文件<input ref="input" type="file" multiple accept=".pdf,.docx,.md,.txt" @change="pick(($event.target as HTMLInputElement).files)"></label>
    </div>
    <p v-if="feedback" class="notice negative" role="alert">{{ feedback }}</p>
    <ul v-if="rows.length" class="kb-files">
      <li v-for="row in rows" :key="row.key" class="kb-document">
        <div class="kb-strip kb-toolbar"><strong>{{ row.upload?.filename || row.file?.name }}</strong>
          <span class="kb-pill">{{ row.error ? '请求失败' : row.upload ? statusLabel[row.upload.status] : '上传中' }}</span>
        </div>
        <small v-if="row.file" class="kb-small">{{ (row.file.size / 1024).toFixed(1) }} KiB</small>
        <p v-if="row.error || row.upload?.error" role="alert" class="notice negative">{{ row.error || row.upload?.error }}</p>
        <div class="kb-actions">
          <button v-if="row.error || row.upload?.status === 'failed'" type="button" class="text-button" :disabled="row.busy" @click="update(row)">重试</button>
          <button type="button" class="text-button" @click="remove(row.key)">移除<span class="sr-only">{{ row.upload?.filename || row.file?.name }}</span></button>
        </div>
      </li>
    </ul>
  </div>
</template>
<style scoped src="./knowledge.css"></style>
<style scoped>
.kb-drop { padding: 28px 16px; text-align: center; border: 1.5px dashed #739bc1; background: #f2f8ff; border-radius: 12px; }
.kb-drop.dragging { background: #deecfd; border-color: var(--link); }
.kb-file-button { display: inline-grid; position: relative; margin-top: 12px; padding: 8px 16px; border: 1px solid var(--line); border-radius: 8px; background: white; color: var(--link); font: inherit; }
.kb-file-button input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.kb-file-button:focus-within { outline: 3px solid var(--link); outline-offset: 2px; }
.kb-files { display: grid; gap: 8px; list-style: none; margin: 0; padding: 0; }
</style>
