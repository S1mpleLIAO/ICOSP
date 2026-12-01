<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { request, type ApiError } from './api'
import { moment } from './dateFormat'
import { knowledgeHome, type knowledgeRoute } from './navigation'
import { basesPath, detailUrl, modeNames, stateNames, type KnowledgeBase } from './knowledge'
import KnowledgeWizard from './KnowledgeWizard.vue'
import KnowledgeDetail from './KnowledgeDetail.vue'

const props = defineProps<{ route: NonNullable<ReturnType<typeof knowledgeRoute>>; token: string; owner: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const rows = ref<KnowledgeBase[]>()
const error = ref('')
const loading = ref(false)
async function refresh() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const result = await request<{ items: KnowledgeBase[] }>(basesPath, 'GET', undefined, props.token)
    rows.value = result.items
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended', '登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { loading.value = false }
}
onMounted(() => { if (props.route.view === 'list') refresh() })
</script>
<template>
  <KnowledgeWizard v-if="route.view === 'new' || route.view === 'add'" :base-id="route.id" :owner="owner" :token="token" @ended="emit('ended',$event)"/>
  <KnowledgeDetail v-else-if="route.view === 'detail' && route.id" :base-id="route.id" :token="token" @ended="emit('ended',$event)"/>
  <section v-else class="kb-surface" aria-labelledby="kb-heading">
    <header class="kb-header">
      <div><h1 id="kb-heading">知识库</h1><p class="lead">管理文档、构建索引，并测试知识片段的召回效果。</p></div>
      <a class="el-button el-button--primary" :href="'/'+knowledgeHome+'/new'">创建知识库</a>
    </header>
    <div class="kb-strip kb-toolbar"><h2>我的知识库 <small v-if="rows" class="kb-small">（{{ rows.length }}）</small></h2>
      <button class="text-button" type="button" :disabled="loading" @click="refresh">刷新列表</button>
    </div>
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <p v-if="loading && !rows" class="kb-muted" role="status">正在加载知识库…</p>
    <div v-if="rows?.length" class="kb-grid">
      <a v-for="base in rows" :key="base.id" :href="detailUrl(base.id)" class="details-card kb-card kb-card-link">
        <div class="kb-strip kb-toolbar">
          <span class="kb-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M4 4.5h6.3L12 6l1.7-1.5H20v15h-6.3L12 21l-1.7-1.5H4zM12 6v15"/></svg></span>
          <span class="kb-pill">{{ stateNames[base.status] }}</span>
        </div>
        <h2>{{ base.name }}</h2><p v-if="base.description" class="kb-muted">{{ base.description }}</p>
        <footer>{{ modeNames[base.mode] }} · {{ base.document_count }} 份文档 · {{ base.chunk_count }} 个分段<br>更新于 {{ moment(base.updated_at) }}</footer>
      </a>
    </div>
    <div v-else-if="rows" class="details-card kb-card jobs-empty">
      <strong>还没有知识库</strong><p>可以上传文档建立索引，也可以先创建空知识库。</p>
    </div>
  </section>
</template>
<style scoped src="./knowledge.css"></style>
