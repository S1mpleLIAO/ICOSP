<script setup lang="ts">
import type { KnowledgeDocument } from './knowledge'
defineProps<{ doc: KnowledgeDocument; rebuilding: boolean }>()
</script>
<template>
  <div v-if="rebuilding || doc.status !== 'ready'" class="progress-info">
    <template v-if="doc.total_chunks != null && doc.total_chunks > 0">
      <span>已处理 {{ doc.processed_chunks }} / {{ doc.total_chunks }} 个分段</span>
      <progress :aria-label="doc.filename + ' 构建进度'" :max="doc.total_chunks" :value="doc.processed_chunks"></progress>
    </template>
    <span v-else>{{ doc.status === 'failed' ? '尚未生成分段' : '正在准备分段' }}</span>
  </div>
</template>
<style scoped>
.progress-info { display: grid; gap: 5px; color: var(--muted); font-size: .82rem; }
progress { accent-color: var(--link); width: min(100%, 320px); height: 10px; }
</style>
