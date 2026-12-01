<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { request, type ApiError } from './api'
import { knowledgeHome } from './navigation'
import { basePath, detailUrl, displaySeparator, modeNames, stateNames, building, type BaseDetail, type KnowledgeDocument } from './knowledge'
import KnowledgeSearch from './KnowledgeSearch.vue'
import KnowledgeSettings from './KnowledgeSettings.vue'

import KnowledgeProgress from './KnowledgeProgress.vue'

const props = defineProps<{ baseId: string; token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const path = basePath(props.baseId)
const base = ref<BaseDetail>()
const tab = ref<'documents'|'search'|'settings'>('documents')
const tabs = {documents:'文档',search:'检索测试',settings:'设置'} as const
const error = ref('')
const documentSearch = ref('')
const visibleDocuments = computed(() => {
  const query = documentSearch.value.trim().toLocaleLowerCase()
  return base.value?.documents.filter(doc => doc.filename.toLocaleLowerCase().includes(query)) ?? []
})
const working = ref(false)
const loading = ref(false)
const message = ref('')
let active = true
let sequence = 0
let timer: ReturnType<typeof setTimeout> | undefined
const reindexing = computed(() => base.value?.pending_mode != null && building(base.value.status))
const readyCount = computed(() => base.value?.documents.filter(doc => doc.status === 'ready').length ?? 0)

function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
  else error.value = problem.message
}
function receive(value: BaseDetail) {
  sequence++
  clearTimeout(timer)
  base.value = value
  if (active && (building(value.status) || value.documents.some(d => building(d.status)))) timer = setTimeout(() => { if (!document.hidden) void refresh() },1800)
}
async function refresh() {
  const id = ++sequence
  clearTimeout(timer)
  loading.value = true
  try {
    const value = await request<BaseDetail>(path,'GET',undefined,props.token)
    if (active && id === sequence) { error.value = ''; receive(value) }
  } catch (e) { if (active && id === sequence) report(e) }
  finally { if (active) loading.value = false }
}
async function apply(doc?: KnowledgeDocument, retry = false) {
  if (working.value || !base.value) return
  working.value = true
  sequence++
  clearTimeout(timer)
  error.value = message.value = ''
  try {
    if (doc) {
      const target = path+'/documents/'+encodeURIComponent(doc.id)
      await request(target+(retry ? '/retry' : ''),retry ? 'POST' : 'PATCH',retry ? {} : {enabled:!doc.enabled},props.token)
      message.value = retry ? '文档已加入构建队列。' : doc.enabled ? '文档已停用，后续检索将跳过此文档。' : '文档已启用。'
    } else {
      await request(path,'PATCH',{model_id:base.value.pending_model_id,mode:base.value.pending_mode},props.token)
      message.value = '已重新提交索引重建。'
    }
    await refresh()
  } catch (e) { report(e) }
  finally { working.value = false }
}
function visible() { if (!document.hidden && !working.value) void refresh() }
onMounted(() => { void refresh(); document.addEventListener('visibilitychange',visible) })
onBeforeUnmount(() => { active = false; clearTimeout(timer); document.removeEventListener('visibilitychange',visible) })
</script>
<template>
  <section class="kb-surface">
    <a class="kb-back" :href="'/'+knowledgeHome">← 返回知识库列表</a>
    <header class="kb-header">
      <div><h1>{{ base?.name || '知识库详情' }}</h1><p v-if="base?.description" class="lead">{{ base.description }}</p></div>
      <a v-if="base && !reindexing" class="el-button el-button--primary" :href="detailUrl(baseId)+'/documents/new'">添加文档</a>
    </header>
    <p v-if="error" class="notice negative" role="alert">{{ error }} <button type="button" class="text-button" :disabled="loading" @click="refresh">刷新</button></p>
    <p v-if="!base && loading" role="status" class="kb-muted">正在加载文档和索引状态…</p>
    <template v-if="base">
      <div class="kb-strip"><span class="kb-pill">{{ stateNames[base.status] }}</span>
        <span class="kb-small">{{ modeNames[base.mode] }} · 已就绪 {{ readyCount }} / {{ base.document_count }} 份文档 · {{ base.chunk_count }} 个分段</span>
      </div>
      <p v-if="base.pending_mode != null" class="kb-muted" role="status">
        {{ base.status === 'failed' ? '索引重建失败，原索引仍可检索。' : '正在重建索引。' }}
        目标模型：{{ base.pending_model_id || '不使用向量模型' }}。
        <button v-if="base.status === 'failed'" type="button" class="text-button" :disabled="working" @click="apply()">重试重建</button>
      </p>
      <p v-if="base.error" class="notice negative" role="alert">{{ base.error }}</p>
      <div class="kb-tabs" role="group" aria-label="知识库视图">
        <button v-for="(label,key) in tabs" :key="key" type="button" :aria-pressed="tab === key" @click="tab = key; message = ''">{{ label }}</button>
      </div>
      <section v-if="tab === 'documents'" class="details-card kb-card kb-form">
        <div class="kb-strip kb-toolbar"><h2>文档列表</h2><button class="text-button" type="button" :disabled="loading || working" @click="refresh">刷新状态</button></div>
        <label v-if="base.documents.length" class="kb-field">查找文档<input v-model="documentSearch" type="search" placeholder="输入文件名"></label>
        <p v-if="message" role="status" class="kb-muted">{{ message }}</p>
        <div v-if="!base.documents.length" class="jobs-empty"><strong>暂无文档</strong><p>添加第一份文档，预览分段并构建索引。</p></div>
        <p v-else-if="!visibleDocuments.length" class="kb-muted">没有匹配的文档。</p>
        <article v-for="doc in visibleDocuments" :key="doc.id" class="kb-document">
          <div class="kb-strip kb-toolbar"><h3>{{ doc.filename }}</h3><span class="kb-pill">{{ stateNames[doc.status] }}</span></div>
          <KnowledgeProgress :doc="doc" :rebuilding="base.pending_mode != null"/>
        <small class="kb-small">已发布 {{ doc.chunk_count }} 个分段 · {{ doc.enabled ? '已启用' : '已停用' }}</small>
          <details><summary class="kb-small">查看分段配置</summary>
            <p class="kb-muted">分隔符 <code>{{ displaySeparator(doc.separator) }}</code> · 长度 {{ doc.chunk_size }} · 重叠 {{ doc.chunk_overlap }}</p>
            <p class="kb-small">规范空白：{{ doc.normalize_whitespace ? '开启' : '关闭' }} · 移除 URL 和邮箱：{{ doc.remove_urls_emails ? '开启' : '关闭' }}</p>
          </details>
          <p v-if="doc.error" class="notice negative">{{ doc.error }}</p>
          <div class="kb-actions">
            <button v-if="doc.status === 'failed'" type="button" class="text-button" :disabled="working || reindexing" @click="apply(doc,true)">重试构建</button>
            <button type="button" class="text-button" :disabled="working || reindexing" @click="apply(doc)">{{ doc.enabled ? '停用文档' : '启用文档' }}</button>
          </div>
        </article>
      </section>
      <KnowledgeSearch v-else-if="tab === 'search'" :base="base" :token="token" @ended="emit('ended',$event)"/>
      <KnowledgeSettings v-else :base="base" :token="token" @saved="receive" @ended="emit('ended',$event)"/>
    </template>
  </section>
</template>
<style scoped src="./knowledge.css"></style>
