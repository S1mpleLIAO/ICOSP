<script setup lang="ts">
import { ref, watch } from 'vue'
import { request, type ApiError } from './api'
import { basePath, retrievalFrom, type KnowledgeBase, type SearchResult } from './knowledge'
import KnowledgeRetrievalFields from './KnowledgeRetrievalFields.vue'

import KnowledgeSearchHit from './KnowledgeSearchHit.vue'

const props = defineProps<{ base: KnowledgeBase; token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const settings = ref(retrievalFrom(props.base))
const query = ref('')
const error = ref('')
const matches = ref<SearchResult[]>()
const busy = ref(false)
watch([query, settings, () => props.base.model_id], () => {
  matches.value = undefined
  error.value = ''
  if (!props.base.model_id) settings.value.mode = 'fulltext'
}, {deep:true})

async function search() {
  if (busy.value || !query.value.trim()) return
  busy.value = true
  error.value = ''
  matches.value = undefined
  try {
    const response = await request<{items:SearchResult[]}>(basePath(props.base.id)+'/retrieve','POST',{...settings.value,query:query.value.trim()},props.token)
    matches.value = response.items
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { busy.value = false }
}
</script>
<template>
  <div class="kb-search">
    <form class="details-card kb-card kb-form" @submit.prevent="search">
      <h2>检索测试</h2>
      <fieldset :disabled="busy" class="kb-form">
        <label class="kb-field">测试问题<textarea v-model.trim="query" rows="4" maxlength="2000" required placeholder="输入想在这些文档中查找的问题"></textarea></label>
        <KnowledgeRetrievalFields v-model="settings" :has-model="!!base.model_id"/>
        <div class="kb-actions"><button class="el-button el-button--primary" type="submit" :disabled="!query">{{ busy ? '正在检索…' : '开始检索' }}</button></div>
      </fieldset>
      <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    </form>
    <section class="details-card kb-card kb-form kb-hits" aria-label="召回结果">
      <h2>召回结果 <small v-if="matches" class="kb-small">（{{ matches.length }}）</small></h2>
      <p v-if="busy" role="status" class="kb-muted">正在查找相关片段…</p>
      <p v-else-if="!matches" class="kb-muted">运行测试后，这里会显示相关片段及其来源。</p>
      <p v-else-if="!matches.length" role="status" class="kb-muted">没有命中片段。可更换关键词或调整分数阈值后再试。</p>
      <KnowledgeSearchHit v-for="(hit,index) in matches" :key="hit.generation+'-'+hit.document_id+'-'+hit.position"
        :hit="hit" :rank="index+1" :base-id="base.id" :token="token" @ended="emit('ended',$event)"/>
    </section>
  </div>
</template>
<style scoped src="./knowledge.css"></style>
<style scoped>
.kb-search { display: grid; grid-template-columns: minmax(225px,.8fr) minmax(0,1.2fr); gap: 16px; align-items: start; }
.kb-hits { align-content: start; }
@media(max-width:790px) { .kb-search { grid-template-columns: minmax(0,1fr); } }
</style>
