<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { request, sessionDraftPrefix, type ApiError } from './api'
import { knowledgeHome, modelsPage } from './navigation'
import { basesPath, basePath, detailUrl, displaySeparator, parseSeparator, defaultRetrieval, describeFragment, embeddingModels, stateNames, building, type BaseDetail, type KnowledgeBase, type Upload, type Preview, type EmbeddingModel } from './knowledge'
import KnowledgeUpload from './KnowledgeUpload.vue'
import KnowledgeRetrievalFields from './KnowledgeRetrievalFields.vue'

import KnowledgeProgress from './KnowledgeProgress.vue'

const props = defineProps<{ token: string; owner: string; baseId?: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const step = ref(1)
const source = ref<'files'|'empty'>(props.baseId ? 'files' : 'empty')
const name = ref('')
const description = ref('')
const models = ref<EmbeddingModel[]>([])
const model = ref<string | null>(null)
const retrieval = ref(defaultRetrieval())
const size = ref(1024)
const overlap = ref(50)
const separatorText = ref('\\n\\n')
const separator = computed(() => parseSeparator(separatorText.value))
const normalizeWhitespace = ref(true)
const removeUrlsEmails = ref(false)
const chunkSettings = computed(() => ({
  chunk_size:size.value, chunk_overlap:overlap.value, separator:separator.value,
  normalize_whitespace:normalizeWhitespace.value, remove_urls_emails:removeUrlsEmails.value,
}))
const uploads = ref<Upload[]>([])
const restoredUploads = ref<Upload[]>([])
const restoreNotice = ref('')
const draftKey = sessionDraftPrefix + 'knowledge.' + encodeURIComponent(props.owner) + ':' + encodeURIComponent(props.baseId ?? 'new')
const ready = ref(false)
const previewId = ref('')
const preview = ref<Preview>()
const previewError = ref('')
const preparing = ref(false)
const busy = ref(false)
const initialized = ref(false)
const result = ref<KnowledgeBase>()
const progress = ref<BaseDetail>()
const error = ref('')
const title = ref<HTMLHeadingElement>()
let active = true
let previewVersion = 0
let previewTimer: ReturnType<typeof setTimeout> | undefined
let progressTimer: ReturnType<typeof setTimeout> | undefined
const validChunks = computed(() => [...separator.value].length > 0 && [...separator.value].length <= 64 && Number.isInteger(size.value) && size.value >= 100 && size.value <= 4000 && Number.isInteger(overlap.value) && overlap.value >= 0 && overlap.value <= 1000 && overlap.value < size.value)
const stepLabels = ['选择数据源','分段与索引','构建进度']
const backUrl = props.baseId ? detailUrl(props.baseId) : '/'+knowledgeHome

function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
  else error.value = problem.message
}
// Keep upload references and form settings in this tab. Document names, content and previews come from the API.
const draft = computed(() => ({
  step:step.value, source:source.value, name:name.value, description:description.value,
  uploadIds:uploads.value.map(u => u.id), previewId:previewId.value, model:model.value,
  retrieval:retrieval.value, size:size.value, overlap:overlap.value,
  separatorText:separatorText.value, normalizeWhitespace:normalizeWhitespace.value, removeUrlsEmails:removeUrlsEmails.value,
}))
function persistDraft() {
  if (!active || !initialized.value || result.value) return
  try { sessionStorage.setItem(draftKey, JSON.stringify(draft.value)) } catch { /* Storage is optional. */ }
}
function clearDraft() {
  try { sessionStorage.removeItem(draftKey) } catch { /* Storage is optional. */ }
}
watch(draft, persistDraft, { deep:true })
async function restoreDraft() {
  let saved: typeof draft.value | null
  try { saved = JSON.parse(sessionStorage.getItem(draftKey) || 'null') }
  catch { clearDraft(); return }
  if (!saved) return
  if (!Array.isArray(saved.uploadIds) || !saved.retrieval) { clearDraft(); return }
  const ids = [...new Set(saved.uploadIds.filter(id => typeof id === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(id)))].slice(0,20)
  const verified = await Promise.all(ids.map(async id => {
    try { return await request<Upload>(basesPath+'/uploads/'+encodeURIComponent(id),'GET',undefined,props.token) }
    catch (e) {
      if ([403,404].includes((e as ApiError).status)) return null
      throw e
    }
  }))
  restoredUploads.value = verified.filter((u): u is Upload => !!u)
  previewId.value = saved.previewId
  filesChanged(restoredUploads.value, restoredUploads.value.length > 0 && restoredUploads.value.every(u => u.status === 'ready'))
  if (!props.baseId) {
    name.value = saved.name
    description.value = saved.description
    source.value = saved.source === 'empty' ? 'empty' : 'files'
    if (!saved.model || models.value.some(m => m.id === saved.model)) model.value = saved.model
    retrieval.value = { ...defaultRetrieval(), ...saved.retrieval }
    if (!model.value) retrieval.value.mode = 'fulltext'
  }
  size.value = saved.size
  overlap.value = saved.overlap
  separatorText.value = saved.separatorText
  normalizeWhitespace.value = saved.normalizeWhitespace
  removeUrlsEmails.value = saved.removeUrlsEmails
  const lost = verified.length !== restoredUploads.value.length
  step.value = saved.step === 2 && ready.value && !lost ? 2 : 1
  restoreNotice.value = lost ? '已恢复草稿，部分上传记录已不可用，请重新选择对应文件。' : '已恢复此标签页中的草稿。'
}
async function setup() {
  busy.value = true
  error.value = ''
  try {
    if (props.baseId) {
      const base = await request<BaseDetail>(basePath(props.baseId),'GET',undefined,props.token)
      name.value = base.name
      size.value = base.chunk_size
      overlap.value = base.chunk_overlap
      separatorText.value = displaySeparator(base.separator)
      normalizeWhitespace.value = base.normalize_whitespace
      removeUrlsEmails.value = base.remove_urls_emails
    } else {
      models.value = await embeddingModels(props.token)
      model.value = models.value.find(m => m.id === 'siliconflow-bge-m3')?.id ?? models.value[0]?.id ?? null
      if (!model.value) retrieval.value.mode = 'fulltext'
    }
    await restoreDraft()
    initialized.value = true
  } catch (e) { report(e) }
  finally { busy.value = false }
}
function filesChanged(items: Upload[], allReady: boolean) {
  uploads.value = items
  ready.value = allReady
  if (!items.some(item => item.id === previewId.value)) previewId.value = items[0]?.id ?? ''
}
async function go(to: number) {
  step.value = to
  error.value = ''
  await nextTick()
  title.value?.focus()
}
async function loadPreview() {
  const version = ++previewVersion
  const id = previewId.value
  if (!id || !validChunks.value) return
  preparing.value = true
  previewError.value = ''
  try {
    const value = await request<Preview>(basesPath+'/uploads/'+id+'/preview','POST',chunkSettings.value,props.token)
    if (active && version === previewVersion) preview.value = value
  } catch (e) {
    if (active && version === previewVersion) {
      const problem = e as ApiError
      if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
      else previewError.value = problem.message
    }
  } finally { if (version === previewVersion) preparing.value = false }
}
watch([step, chunkSettings, previewId, source], () => {
  clearTimeout(previewTimer)
  previewVersion++
  preview.value = undefined
  previewError.value = ''
  preparing.value = false
  if (step.value === 2 && source.value === 'files' && validChunks.value && previewId.value) {
    preparing.value = true
    previewTimer = setTimeout(loadPreview,300)
  }
})
watch(model, id => { if (!id) retrieval.value.mode = 'fulltext' })

async function pollBuild() {
  clearTimeout(progressTimer)
  if (!result.value) return
  try {
    progress.value = await request<BaseDetail>(basePath(result.value.id),'GET',undefined,props.token)
    error.value = ''
  } catch (e) { if (active) report(e); return }
  if (active && (building(progress.value.status) || progress.value.documents.some(doc => building(doc.status)))) progressTimer = setTimeout(pollBuild,1800)
}
async function create() {
  if (busy.value || !initialized.value) return
  const empty = !props.baseId && source.value === 'empty'
  if (!empty && (!ready.value || !validChunks.value || !preview.value)) return
  const fields = { upload_ids:empty ? [] : uploads.value.map(u => u.id),...chunkSettings.value }
  busy.value = true
  error.value = ''
  try {
    if (props.baseId) result.value = await request<KnowledgeBase>(basePath(props.baseId)+'/documents','POST',fields,props.token)
    else result.value = await request<KnowledgeBase>(basesPath,'POST',{...fields,...retrieval.value,model_id:model.value,name:name.value.trim(),description:description.value.trim()},props.token)
    clearDraft()
    if (empty) { location.replace(detailUrl(result.value.id)); return }
    history.replaceState(null,'',detailUrl(result.value.id))
    await go(3)
    await pollBuild()
  } catch (e) { report(e) }
  finally { busy.value = false }
}
function firstStep() {
  if (source.value === 'empty') void create()
  else if (ready.value) void go(2)
}
onMounted(() => { void setup(); window.addEventListener('pagehide',persistDraft) })
onBeforeUnmount(() => { active = false; window.removeEventListener('pagehide',persistDraft); previewVersion++; clearTimeout(previewTimer); clearTimeout(progressTimer) })
</script>
<template>
  <section class="kb-surface">
    <a class="kb-back" :href="backUrl">← {{ baseId ? '返回知识库详情' : '返回知识库列表' }}</a>
    <header class="kb-header"><div><h1 ref="title" tabindex="-1">{{ baseId ? '添加文档' : '创建知识库' }}</h1>
      <p v-if="baseId && name" class="lead">{{ name }}</p></div></header>
    <ol v-if="source === 'files'" class="kb-steps" aria-label="创建步骤">
      <li v-for="(label,index) in stepLabels" :key="label" :aria-current="step === index+1 ? 'step' : undefined"><b>{{ index+1 }}</b>{{ label }}</li>
    </ol>
    <p v-if="error" role="alert" class="notice negative">{{ error }}
      <button v-if="!initialized || step === 3" type="button" class="text-button" @click="step === 3 ? pollBuild() : setup()">重试</button>
    </p>
    <p v-if="restoreNotice && step < 3" role="status" class="kb-muted">{{ restoreNotice }}</p>
    <p v-if="!initialized && busy" role="status">正在加载配置…</p>
    <form v-show="step === 1 && initialized" class="details-card kb-card kb-form" @submit.prevent="firstStep">
      <template v-if="!baseId">
        <label class="kb-field">知识库名称<input v-model.trim="name" required maxlength="80" placeholder="例如：运维手册"></label>
        <label class="kb-field">描述（选填）<textarea v-model="description" rows="2" maxlength="1000" placeholder="说明知识库包含哪些资料"></textarea></label>
        <fieldset class="kb-form"><legend>初始文档</legend><div class="kb-actions">
          <label><input type="radio" v-model="source" value="empty"> 建库后添加</label>
          <label><input type="radio" v-model="source" value="files"> 同时导入文档</label>
        </div></fieldset>
      </template>
      <KnowledgeUpload v-if="initialized" :restored="restoredUploads" v-show="source === 'files'" :token="token" @change="filesChanged" @ended="emit('ended',$event)"/>
      <p v-if="source === 'empty'" class="kb-muted">创建后可在知识库内添加文档、配置索引和检索方式。</p>
      <div class="kb-actions"><button class="el-button el-button--primary" type="submit" :disabled="busy || (source === 'files' && !ready)">{{ source === 'empty' ? '创建知识库' : '下一步' }}</button></div>
    </form>
    <form v-if="step === 2" class="kb-form" @submit.prevent="create">
      <div class="kb-preview-grid">
        <section class="details-card kb-card kb-form">
          <h2>通用分段</h2>
          <label class="kb-field">分隔符<input v-model="separatorText" type="text" required maxlength="128" placeholder="\n\n"><small>使用 \n 表示换行，\n\n 表示空行，也可输入自定义分隔符。</small></label>
          <label class="kb-field">最大分段长度（字符）<input v-model.number="size" required type="number" min="100" max="4000"></label>
          <label class="kb-field">分段重叠长度（字符）<input v-model.number="overlap" required type="number" min="0" :max="Math.min(1000, size - 1)"><small>相邻片段保留重叠文本，延续段落上下文。</small></label>
          <fieldset class="kb-form"><legend>文本预处理</legend>
            <label><input v-model="normalizeWhitespace" type="checkbox"> 规范空白字符</label>
            <label><input v-model="removeUrlsEmails" type="checkbox"> 移除 URL 和邮箱地址</label>
          </fieldset>
          <template v-if="!baseId"><h2>索引与检索</h2>
            <label class="kb-field">Embedding 模型<select v-model="model">
              <option :value="null">不使用向量模型</option><option v-for="m in models" :key="m.id" :value="m.id">{{ m.name }}</option>
            </select></label><a v-if="!models.length" :href="'/'+modelsPage">管理模型</a>
            <KnowledgeRetrievalFields v-model="retrieval" :has-model="!!model"/>
          </template>
        </section>
        <section class="details-card kb-card kb-form kb-preview" aria-label="分段预览">
          <h2>分段预览</h2><label class="kb-field">预览文档<select v-model="previewId">
            <option v-for="u in uploads" :key="u.id" :value="u.id">{{ u.filename }}</option>
          </select></label>
          <p v-if="!validChunks" class="kb-muted">请检查分段长度、重叠长度和分隔符（1 至 64 个字符）。</p>
          <p v-else-if="preparing" role="status" class="kb-muted">正在生成预览…</p>
          <p v-else-if="previewError" role="alert" class="notice negative">{{ previewError }} <button class="text-button" type="button" @click="loadPreview">重试</button></p>
          <template v-else-if="preview"><p class="kb-muted">共 {{ preview.chunk_count }} 个分段，展示前 {{ preview.chunks.length }} 个。</p>
            <div class="kb-preview-list"><article v-for="part in preview.chunks" :key="part.position" class="kb-result">
              <h3>{{ describeFragment(part) }}</h3><p class="kb-fragment">{{ part.text }}</p></article></div>
          </template>
        </section>
      </div>
      <div class="kb-actions"><button type="button" class="el-button" :disabled="busy" @click="go(1)">上一步</button>
        <button type="submit" class="el-button el-button--primary" :disabled="busy || !preview || !validChunks">{{ busy ? '正在提交…' : '保存并构建' }}</button></div>
    </form>
    <section v-if="step === 3 && result" class="details-card kb-card kb-form">
      <h2>索引构建进度</h2><small class="kb-small">当前知识库的文档状态</small>
      <p role="status">{{ stateNames[(progress || result).status] }} · {{ (progress || result).chunk_count }} 个分段</p>
      <div v-for="doc in progress?.documents" :key="doc.id" class="kb-document">
        <div class="kb-strip kb-toolbar"><strong>{{ doc.filename }}</strong><span class="kb-pill">{{ stateNames[doc.status] }}</span></div>
        <KnowledgeProgress :doc="doc" :rebuilding="progress?.pending_mode != null"/>
        <small class="kb-small">已发布 {{ doc.chunk_count }} 个分段</small><p v-if="doc.error" class="notice negative">{{ doc.error }}</p>
      </div>
      <div class="kb-actions"><a class="el-button el-button--primary" :href="detailUrl(result.id)">进入知识库</a></div>
    </section>
  </section>
</template>
<style scoped src="./knowledge.css"></style>
<style scoped>
.kb-steps { list-style: none; display: flex; flex-wrap: wrap; gap: 8px 20px; margin: 0; padding: 0; }
.kb-steps li { display: flex; gap: 7px; align-items: center; color: var(--muted); font-size: .9rem; }
.kb-steps b { display: inline-grid; place-items: center; width: 25px; height: 25px; background: #e3edf7; border: 1px solid var(--line); border-radius: 50%; }
.kb-steps [aria-current] { color: var(--link); font-weight: 650; }
.kb-steps [aria-current] b { background: var(--link); color: white; }
.kb-form legend { font-weight: 620; margin-bottom: 8px; }
.kb-preview-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); align-items: start; gap: 16px; }
.kb-preview-list { max-height: 68vh; overflow: auto; display: grid; gap: 10px; }
@media(max-width:790px) { .kb-preview-grid { grid-template-columns: minmax(0,1fr); } }
</style>
