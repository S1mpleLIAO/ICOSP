<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref } from 'vue'
import WorkspaceHeader from './WorkspaceHeader.vue'
import ProfileView from './ProfileView.vue'
import AdminView from './AdminView.vue'
import RecoveryView from './RecoveryView.vue'
import ComputeWorkspace from './ComputeWorkspace.vue'
import AgentGatewayWorkspace from './AgentGatewayWorkspace.vue'
import AigcVideo from './AigcVideo.vue'
import PlatformWorkspace from './PlatformWorkspace.vue'
import GroupRequestsView from './GroupRequestsView.vue'
import { ApiError, request, type Profile, type Session } from './api'
import { platformFor, roboticsRoute } from './navigation'
const RoboticsWorkspace = defineAsyncComponent(() => import('./RoboticsWorkspace.vue'))
const props = defineProps<{ path: string; section?: number; session: Session; challenge: string }>()
const emit = defineEmits<{ ended: [message?: string] }>()
const profile = ref<Profile>()
const editor = ref<InstanceType<typeof ProfileView>>()
const agents = ref<InstanceType<typeof AgentGatewayWorkspace>>()
const loading = ref(false)
const signingOut = ref(false)
const error = ref('')
const product = computed(() => platformFor(props.path))
const denied = computed(() => (props.path.startsWith('admin/') || props.path.startsWith('platforms/compute/admin/') || props.path.startsWith('platforms/agents/admin/')) && profile.value && !profile.value.is_superadmin)
let active = true
function failure(e: unknown) {
  if (!active) return
  const problem = e as ApiError
  if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
  else error.value = problem.message
}
async function loadProfile() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const value = await request<Profile>('/me/profile','GET',undefined,props.session.access_token)
    if (active) profile.value = value
  } catch (e) { failure(e) }
  finally { loading.value = false }
}
function visible() { if (document.visibilityState === 'visible') loadProfile() }
function restore(event: PageTransitionEvent) { if (event.persisted) loadProfile() }
async function signOut() {
  if (signingOut.value) return
  signingOut.value = true
  try {
    await request('/auth/sessions/current','DELETE',undefined,props.session.access_token)
    if (active) emit('ended')
  } catch (e) { failure(e) }
  finally { signingOut.value = false }
}
function guarded(action: () => void) {
  const current = editor.value ?? agents.value
  if (current) current.beforeLeave(action)
  else action()
}
function navigate(path: string) { guarded(() => window.location.assign('/'+path)) }
function revokeAdmin() { if (profile.value) profile.value = {...profile.value,is_superadmin:false} }
onMounted(() => { loadProfile(); document.addEventListener('visibilitychange',visible); window.addEventListener('pageshow',restore) })
onBeforeUnmount(() => { active = false; document.removeEventListener('visibilitychange',visible); window.removeEventListener('pageshow',restore) })
defineExpose({ guarded, hasUnsaved: () => (editor.value ?? agents.value)?.isDirty() ?? false })
</script>
<template>
  <div class="workspace">
    <WorkspaceHeader :path="path" :section="section" :profile="profile" :busy="signingOut" @logout="guarded(signOut)" @navigate="navigate">
      <div v-if="error" class="workspace-feedback notice negative" role="alert">{{ error }} <button class="text-button" type="button" @click="loadProfile">重试</button></div>
      <main v-if="!profile" class="profile-main"><p v-if="loading" role="status">正在载入账户…</p></main>
      <main v-else-if="denied" class="profile-main"><section class="details-card"><h1>无权访问</h1><p class="lead">此管理页面仅向超级管理员开放。</p><a href="/profile" class="text-button">返回个人管理</a></section></main>
      <main v-else-if="product" class="profile-main platform-main"><ComputeWorkspace v-if="product.key === 'compute'" :session="session" :path="path" :admin="profile.is_superadmin" @ended="emit('ended',$event)"/><AgentGatewayWorkspace :owner="profile.user_id" ref="agents" v-else-if="product.key === 'agents'" :session="session" :path="path" :admin="profile.is_superadmin" @denied="revokeAdmin" @ended="emit('ended',$event)"/><RoboticsWorkspace v-else-if="product.key === 'robotics'" :session="session" :page="roboticsRoute(path)?.key || 'studio'" @navigate="navigate" @ended="emit('ended',$event)"/><AigcVideo v-else-if="product.key === 'aigc' && !section" :session="session" @ended="emit('ended',$event)"/><PlatformWorkspace v-else :platform="product.key" :section="section || 1"/></main>
      <main v-else-if="path === 'my/groups' || path === 'admin/group-requests'" class="profile-main">
        <GroupRequestsView :session="session" :review="path === 'admin/group-requests'" @ended="emit('ended',$event)"/>
      </main>
      <ProfileView v-else-if="path === 'profile'" ref="editor" :session="session" :initial-profile="profile" @updated="profile=$event" @ended="emit('ended',$event)"/>
      <AdminView v-else-if="path.startsWith('admin/')" :path="path" :session="session" @denied="revokeAdmin" @ended="emit('ended',$event)"/>
      <main v-else-if="path === 'forgot-password' || path === 'reset-password'" class="profile-main recovery-main">
        <RecoveryView workspace :email="profile.verified_email" :page="path" :challenge="challenge" @ended="emit('ended',$event)"/>
      </main>
    </WorkspaceHeader>
  </div>
</template>
