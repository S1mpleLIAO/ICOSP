<script setup lang="ts">
import { computed, ref } from 'vue'
import type { AgentTool } from './agentApps'

const selected = defineModel<string[]>({ required: true })
const props = defineProps<{ tools: AgentTool[]; disabled: boolean }>()
const search = ref('')
const groups = computed(() => {
  const term = search.value.trim().toLowerCase()
  const grouped = new Map<string, AgentTool[]>()
  const unavailable = selected.value.filter(id => !props.tools.some(tool => tool.id === id)).map(id => ({
    id, name: id, group: '已不可用', description: '取消勾选可从草稿移除。'
  }))
  for (const tool of [...props.tools, ...unavailable]) {
    if (![tool.name, tool.description, tool.group, tool.id].some(value => value.toLowerCase().includes(term))) continue
    if (!grouped.has(tool.group)) grouped.set(tool.group, [])
    grouped.get(tool.group)!.push(tool)
  }
  return Array.from(grouped)
})
</script>
<template>
  <details class="picker">
    <summary>选择工具 <span>已启用 {{ selected.length }} 项</span></summary>
    <div class="tool-list">
      <label class="sr-only" for="agent-tool-search">搜索工具</label>
      <input id="agent-tool-search" v-model="search" type="search" placeholder="搜索工具名称、来源或用途" @keydown.enter.prevent>
      <p v-if="!groups.length" class="subtle">{{ search ? '没有匹配的工具。' : '暂无可用工具。' }}</p>
      <fieldset v-for="[group, items] in groups" :key="group" :disabled="disabled">
        <legend>{{ group }}</legend>
        <label v-for="tool in items" :key="tool.id" class="tool-row">
          <input v-model="selected" type="checkbox" :value="tool.id">
          <span>{{ tool.name }}<small>{{ tool.description }}</small></span>
        </label>
      </fieldset>
    </div>
  </details>
</template>
<style scoped>
.picker { border: 1px solid var(--line); background: white; border-radius: 8px; overflow: hidden; }
summary { padding: 12px; cursor: pointer; color: var(--ink); font-size: .9rem; }
summary span { float: right; font-size: .8rem; color: var(--muted); }
summary:focus-visible { outline: 2px solid var(--link); outline-offset: -3px; }
.tool-list { padding: 4px 12px 12px; display: grid; gap: 12px; max-height: 22rem; overflow: auto; }
.tool-list input[type=search] { width: 100%; padding: 9px 10px; border: 1px solid var(--line); border-radius: 6px; color: var(--ink); }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
legend { font-size: .8rem; color: var(--muted); font-weight: 650; padding: 0; }
.tool-row { display: flex; align-items: flex-start; gap: 9px; padding: 9px 2px; cursor: pointer; font-size: .9rem; }
.tool-row input { margin: 4px 0 0; flex: none; }
.tool-row small { display: block; color: var(--muted); line-height: 1.55; overflow-wrap: anywhere; }
</style>
