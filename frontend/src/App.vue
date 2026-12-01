<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import AuthView from './AuthView.vue'
import WorkspaceView from './WorkspaceView.vue'
import { defaultPage, pageTitle, protectedPath } from './navigation'
import RecoveryView from './RecoveryView.vue'
import { consumeChallenge, readSession, storeSession, type Session } from './api'

const workspace = ref<InstanceType<typeof WorkspaceView>>()
let displayedUrl = ''
const session = ref(readSession())
const challenge = ref('')
const route = ref('login')
const notice = ref('')
const identifier = ref('')
let timer: ReturnType<typeof setTimeout> | undefined

function show(page: string, replace = false, query = '', returnTo = '') {
  const target = '/' + page + query
  if (location.pathname+location.search+location.hash !== target || returnTo) {
    const state = returnTo ? {icospReturn:returnTo} : null
    if (replace) history.replaceState(state,'',target)
    else history.pushState(state,'',target)
  }
  route.value = page
  displayedUrl = target
  document.title = pageTitle(page) + ' · ICOSP'
}
function syncLocation() {
  const link = consumeChallenge()
  challenge.value = link?.token || ''
  const path = location.pathname.replace(/^\/|\/$/g, '')
  if (link) show(link.purpose === 'reset' ? 'reset-password' : 'register',true)
  else if (protectedPath(path)) {
    const query = path.startsWith('admin/') || path === 'my/groups' || path.startsWith('platforms/compute') || path === 'platforms/agents/history' ? location.search : ''
    const legacy = new URLSearchParams(query)
    const target = path === 'platforms/compute' && (legacy.has('job') || legacy.has('page')) ? path+'/jobs' : path
    if (session.value) show(target,true,query)
    else show('login',true,'','/'+target+query)
  } else if (path === 'forgot-password' || path === 'reset-password') show(path,true)
  else if (session.value) show(defaultPage,true)
  else show(path === 'register' ? path : 'login',true)
}
function historyChanged() {
  const destination = location.pathname + location.search + location.hash
  if (workspace.value?.hasUnsaved() && destination !== displayedUrl) {
    history.pushState(null,'',displayedUrl)
    workspace.value.guarded(() => location.assign(destination))
  } else syncLocation()
}
function syncHash() {
  if (/^#(?:register|reset)\?/.test(location.hash)) syncLocation()
}
function openPage(page: 'login' | 'register' | 'profile', hint = '') {
  challenge.value = ''
  notice.value = ''
  identifier.value = hint
  show(session.value ? (page === 'profile' ? 'profile' : defaultPage) : page)
}
function endSession(message = '') {
  storeSession(null)
  session.value = null
  challenge.value = ''
  identifier.value = ''
  notice.value = message
  show('login', true)
}
function login(value: Session) {
  storeSession(value)
  session.value = value
  challenge.value = ''
  notice.value = ''
  const target = history.state?.icospReturn
  if (typeof target === 'string' && target.startsWith('/') && !target.startsWith('//')) {
    const url = new URL(target,location.origin)
    const path = url.pathname.slice(1)
    if (url.origin === location.origin && protectedPath(path)) { show(path,true,url.search); return }
  }
  show(defaultPage,true)
}
function checkExpiry() {
  clearTimeout(timer)
  if (!session.value) return
  const remaining = Date.parse(session.value.expires_at) - Date.now()
  if (remaining <= 0 || !Number.isFinite(remaining)) endSession('登录已过期，请重新登录。')
  else timer = setTimeout(checkExpiry, Math.min(remaining, 2_147_000_000))
}
function restore(event: PageTransitionEvent) {
  if (event.persisted) {
    session.value = readSession()
    syncLocation()
    checkExpiry()
  }
}
syncLocation()
watch(session, checkExpiry, { immediate: true })
onMounted(() => {
  window.addEventListener('popstate', historyChanged)
  window.addEventListener('hashchange', syncHash)
  window.addEventListener('pageshow', restore)
  document.addEventListener('visibilitychange', checkExpiry)
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  window.removeEventListener('popstate', historyChanged)
  window.removeEventListener('hashchange', syncHash)
  window.removeEventListener('pageshow', restore)
  document.removeEventListener('visibilitychange', checkExpiry)
})
</script>

<template>
  <ElConfigProvider :locale="zhCn">
    <WorkspaceView v-if="session && route !== 'register' && route !== 'login'" ref="workspace" :key="session.user_id + session.expires_at + route + challenge" :path="route" :challenge="challenge" :session="session" @ended="endSession"/>
    <RecoveryView v-else-if="route === 'forgot-password' || route === 'reset-password'" :key="route + challenge" :page="route"
      :challenge="challenge" @ended="endSession"/>
    <AuthView v-else :key="route + challenge" :page="route === 'register' ? 'register' : 'login'"
      :challenge="challenge" :notice="notice" :has-session="!!session" :identifier="identifier" @login="login" @open="openPage" />
  </ElConfigProvider>
</template>
