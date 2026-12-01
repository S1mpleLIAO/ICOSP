<script setup lang="ts">
import { ref } from 'vue'
import { agentHome, agentPages, appEditorRoute, integrationTab, knowledgeRoute, workflowHome } from './navigation'
import type { Session } from './api'
import GatewayCall from './GatewayCall.vue'
import GatewayHistory from './GatewayHistory.vue'
import GatewayAdmin from './GatewayAdmin.vue'
import AgentAppList from './AgentAppList.vue'
import AgentAppEditor from './AgentAppEditor.vue'
import KnowledgeWorkspace from './KnowledgeWorkspace.vue'
import IntegrationsWorkspace from './IntegrationsWorkspace.vue'
import './compute-workspace.css'

const props = defineProps<{ path: string; session: Session; admin: boolean; owner: string }>()
const emit = defineEmits<{ ended: [message: string]; denied: [] }>()
const editor = ref<InstanceType<typeof AgentAppEditor>>()
const editRoute = appEditorRoute(props.path)
const knowledge = knowledgeRoute(props.path)
const integration = integrationTab(props.path)
const page = agentPages.find(item => item.path === props.path)
function beforeLeave(proceed: () => void) {
  if (editor.value) editor.value.beforeLeave(proceed)
  else proceed()
}
function follow(event: MouseEvent) {
  if (event.defaultPrevented || event.button || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) return
  const target = (event.target as Element).closest<HTMLAnchorElement>('a[href]')
  if (!target || target.target === '_blank' || target.hasAttribute('download')) return
  event.preventDefault()
  beforeLeave(() => location.assign(target.href))
}
defineExpose({ beforeLeave, isDirty: () => editor.value?.isDirty() ?? false })
</script>
<template>
  <div class="compute-content" @click="follow">
    <AgentAppEditor v-if="editRoute" ref="editor" :app-id="editRoute.id" :route-kind="editRoute.kind" :token="session.access_token" @ended="emit('ended',$event)"/>
    <AgentAppList v-else-if="path === agentHome || path === workflowHome" :kind="path === agentHome ? 'agent' : 'workflow'" :token="session.access_token" @ended="emit('ended',$event)"/>
    <KnowledgeWorkspace v-else-if="knowledge" :route="knowledge" :owner="owner" :token="session.access_token" @ended="emit('ended',$event)"/>
    <IntegrationsWorkspace v-else-if="integration" :tab="integration" :token="session.access_token" :admin="admin" @ended="emit('ended',$event)"/>
    <template v-else-if="page">
      <header class="directory-title"><div><h1>{{ page.name }}</h1>
        <p class="lead">{{ page.admin ? '配置本机端点、调用频率与账号权限。' : path === agentHome+'/gateway' ? '调用本机内置文本服务，查看字符数与行数。' : '查看本账号的调用时间、路由端点与处理结果。' }}</p>
      </div></header>
      <GatewayAdmin v-if="page.admin && admin" :token="session.access_token" @denied="emit('denied')" @ended="emit('ended',$event)"/>
      <GatewayCall v-else-if="path === agentHome+'/gateway'" :token="session.access_token" @ended="emit('ended',$event)"/>
      <GatewayHistory v-else-if="!page.admin" :token="session.access_token" @ended="emit('ended',$event)"/>
    </template>
  </div>
</template>
