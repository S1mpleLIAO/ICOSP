<script setup lang="ts">
import { modeNames, type RetrievalSettings } from './knowledge'
const settings = defineModel<RetrievalSettings>({ required: true })
defineProps<{ hasModel: boolean }>()
</script>
<template>
  <div class="kb-form">
    <label class="kb-field">检索方式
      <select v-model="settings.mode">
        <option v-for="(label, key) in modeNames" :key="key" :value="key" :disabled="!hasModel && key !== 'fulltext'">{{ label }}</option>
      </select>
      <small>{{ settings.mode === 'vector' ? '按查询与文档片段的语义相似度匹配。' : settings.mode === 'fulltext' ? '查找包含查询关键词的文档片段。' : '综合语义相似度与关键词匹配结果。' }}</small>
    </label>
    <div class="kb-pair">
      <label class="kb-field">返回分段数（Top K）
        <input v-model.number="settings.top_k" type="number" min="1" max="50" required>
      </label>
      <label class="kb-field">分数阈值
        <input :value="settings.score_threshold ?? ''" type="number" min="0" max="1" step="any" placeholder="不设阈值"
          @input="settings.score_threshold = ($event.target as HTMLInputElement).value === '' ? null : ($event.target as HTMLInputElement).valueAsNumber">
      </label>
    </div>
    <label v-if="settings.mode === 'hybrid'" class="kb-field">混合权重
      <input v-model.number="settings.semantic_weight" type="range" min="0" max="1" step=".01">
      <small>语义 {{ Math.round(settings.semantic_weight * 100) }}% · 关键词 {{ 100 - Math.round(settings.semantic_weight * 100) }}%</small>
    </label>
  </div>
</template>
<style scoped src="./knowledge.css"></style>
