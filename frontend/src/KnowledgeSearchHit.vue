<script setup lang="ts">
import { ref } from 'vue'
import { request, type ApiError } from './api'
import { basePath, describeFragment, type Fragment, type SearchResult } from './knowledge'

const props = defineProps<{ hit: SearchResult; rank: number; baseId: string; token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const opened = ref(false)
const loading = ref(false)
const error = ref('')
const chunks = ref<Fragment[]>([])
const regionId = 'kb-context-'+props.hit.document_id+'-'+props.hit.position
async function toggle() {
  opened.value = !opened.value
  if (!opened.value || loading.value) return
  loading.value = true
  error.value = ''
  chunks.value = []
  try {
    const hit = props.hit
    const path = basePath(props.baseId)+'/documents/'+encodeURIComponent(hit.document_id)+'/chunks/'+hit.position+'/context'
    const data = await request<{chunks:Fragment[]}>(path+'?'+new URLSearchParams({generation:hit.generation}),'GET',undefined,props.token)
    chunks.value = data.chunks
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else if (problem.status === 409) error.value = '文档索引已更新，请重新运行检索后查看上下文。'
    else if (problem.status === 404) error.value = '此片段已无法访问，文档可能已停用。'
    else error.value = problem.message
  } finally { loading.value = false }
}
</script>
<template>
  <article class="kb-result">
    <div class="kb-strip kb-toolbar"><h3>{{ rank }}. {{ hit.filename }}</h3><span class="kb-pill">得分 {{ hit.score.toFixed(3) }}</span></div>
    <template v-if="!opened || loading || error"><small class="kb-small">{{ describeFragment(hit) }}</small><p class="kb-fragment">{{ hit.text }}</p></template>
    <div class="kb-actions"><button type="button" class="text-button" :aria-expanded="opened" :aria-controls="regionId" @click="toggle">{{ opened ? '收起上下文' : '查看上下文' }}</button></div>
    <div v-if="opened" :id="regionId" class="context" :aria-label="hit.filename + ' 的片段上下文'">
      <p v-if="loading" role="status" class="kb-muted">正在加载相邻片段…</p>
      <p v-else-if="error" role="alert" class="notice negative">{{ error }}</p>
      <section v-for="part in chunks" :key="part.position" class="context-part" :class="{ current: part.position === hit.position }">
        <h4>{{ part.position === hit.position ? '命中分段' : part.position < hit.position ? '上一分段' : '下一分段' }}</h4>
        <small class="kb-small">{{ describeFragment(part) }}</small><p class="kb-fragment">{{ part.text }}</p>
      </section>
    </div>
  </article>
</template>
<style scoped src="./knowledge.css"></style>
<style scoped>
.context { display: grid; gap: 12px; }
.context-part { border-inline-start: 3px solid var(--line); padding: 6px 10px; display: grid; gap: 5px; }
.context-part.current { border-color: var(--link); background: #edf5ff; }
.context-part h4 { margin: 0; font-size: .88rem; }
</style>
