<script setup lang="ts">
import { defineAsyncComponent, ref, watch } from 'vue'
import type { IntegrationTab } from './navigation'
import IntegratedSkills from './IntegratedSkills.vue'
import IntegratedTools from './IntegratedTools.vue'
import ModelRegistry from './ModelRegistry.vue'

const McpConnections = defineAsyncComponent(() => import('./McpConnections.vue'))
const OpenApiTools = defineAsyncComponent(() => import('./OpenApiTools.vue'))
const WorkflowTools = defineAsyncComponent(() => import('./WorkflowTools.vue'))
const creator = ref<{openCreate?: () => void; openImport?: () => void}>()
watch(creator, component => {
  const url = new URL(location.href)
  if (!component || url.searchParams.get('new') !== '1') return
  if (component.openCreate) component.openCreate()
  else if (component.openImport) component.openImport()
  else return
  url.searchParams.delete('new')
  history.replaceState(history.state, '', url)
}, {flush:'post'})
defineProps<{ tab: IntegrationTab; token: string; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
</script>
<template>
  <div class="integration-body">
    <IntegratedTools v-if="tab === 'tools'" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
    <McpConnections v-else-if="tab === 'tools/mcp'" ref="creator" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
    <OpenApiTools v-else-if="tab === 'tools/openapi'" ref="creator" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
    <WorkflowTools v-else-if="tab === 'tools/workflows'" ref="creator" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
    <IntegratedSkills v-else-if="tab === 'skills'" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
    <ModelRegistry v-else :key="tab" :view="tab" :token="token" :admin="admin" @ended="emit('ended',$event)"/>
  </div>
</template>
<style scoped>
.integration-body { min-width: 0; }
</style>
