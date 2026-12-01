<script setup lang="ts">
import { ref } from 'vue'
import { agentHome, agentPages, agentAppId, agentEditorTitle } from './navigation'
import type { Session } from './api'
import GatewayCall from './GatewayCall.vue'
import GatewayHistory from './GatewayHistory.vue'
import GatewayAdmin from './GatewayAdmin.vue'
import AgentAppList from './AgentAppList.vue'
import AgentAppEditor from './AgentAppEditor.vue'
import './compute-workspace.css'

const props = defineProps<{ path: string; session: Session; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string]; denied: [] }>()
const editor = ref<InstanceType<typeof AgentAppEditor>>()
const editorTitle = agentEditorTitle(props.path)
const page = agentPages.find(item => item.path === props.path)
const gatewayPages = agentPages.filter(item => item.path !== agentHome && !item.admin)
function beforeLeave(proceed: () => void) {
  if (editor.value) editor.value.beforeLeave(proceed)
  else proceed()
}
function follow(event: MouseEvent) {
  if (event.button || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) return
  const target = (event.target as Element).closest<HTMLAnchorElement>('a[href]')
  if (!target) return
  event.preventDefault()
  beforeLeave(() => location.assign(target.href))
}
defineExpose({ beforeLeave, isDirty: () => editor.value?.isDirty() ?? false })
</script>
<template>
  <div class="compute-shell" @click="follow">
    <nav class="details-card compute-menu" aria-label="智能体导航">
      <h2>智能体</h2>
      <div class="compute-menu-group"><h3>应用开发</h3>
        <a :href="'/'+agentHome" :aria-current="path === agentHome ? 'page' : editorTitle ? 'location' : undefined">我的应用</a>
      </div>
      <div class="compute-menu-group"><h3>模型网关</h3>
        <a v-for="item in gatewayPages" :key="item.path" :href="'/'+item.path"
          :aria-current="item.path === path ? 'page' : undefined">{{ item.name }}</a>
      </div>
      <div v-if="admin" class="compute-menu-group"><h3>平台管理</h3>
        <a :href="'/'+agentHome+'/admin/gateway'" :aria-current="page?.admin ? 'page' : undefined">网关管理</a>
      </div>
    </nav>
    <div class="compute-content">
      <AgentAppEditor v-if="editorTitle" ref="editor" :app-id="agentAppId(path)" :token="session.access_token" @ended="emit('ended',$event)"/>
      <AgentAppList v-else-if="path === agentHome" :token="session.access_token" @ended="emit('ended',$event)"/>
      <template v-else-if="page">
        <header class="directory-title"><div><h1>{{ page.name }}</h1>
          <p class="lead">{{ page.admin ? '配置本机端点、调用频率与账号权限。' : path === agentHome+'/gateway' ? '调用本机内置文本服务，查看字符数与行数。' : '查看本账号的调用时间、路由端点与处理结果。' }}</p>
        </div></header>
        <GatewayAdmin v-if="page.admin && admin" :token="session.access_token" @denied="emit('denied')" @ended="emit('ended',$event)"/>
        <GatewayCall v-else-if="path === agentHome+'/gateway'" :token="session.access_token" @ended="emit('ended',$event)"/>
        <GatewayHistory v-else-if="!page.admin" :token="session.access_token" @ended="emit('ended',$event)"/>
      </template>
    </div>
  </div>
</template>
<style scoped>
.compute-menu-group a[aria-current=location] { background: #deecfd; color: var(--link); font-weight: 660; }
</style>
