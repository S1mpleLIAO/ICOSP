<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import AuthView from './AuthView.vue'
import ProfileView from './ProfileView.vue'
import { consumeChallenge, readSession, storeSession, type Session } from './api'

type Page = 'login' | 'register' | 'profile'
const session = ref(readSession())
const challenge = ref('')
const route = ref<Page>('login')
const notice = ref('')
const identifier = ref('')
let timer: ReturnType<typeof setTimeout> | undefined

function show(page: Page, replace = false) {
  if (location.pathname !== '/' + page || location.search || location.hash) {
    if (replace) history.replaceState(null, '', '/' + page)
    else history.pushState(null, '', '/' + page)
  }
  route.value = page
  document.title = { login: '登录账户', register: '注册账户', profile: '个人资料' }[page] + ' · ICOSP'
}
function syncLocation() {
  const token = consumeChallenge()
  challenge.value = token
  if (token) show('register', true)
  else if (session.value) show('profile', true)
  else show(location.pathname.replace(/\/$/, '') === '/register' ? 'register' : 'login', true)
}
function syncHash() {
  if (location.hash.startsWith('#register?')) syncLocation()
}
function openPage(page: Page, hint = '') {
  challenge.value = ''
  notice.value = ''
  identifier.value = hint
  show(session.value ? 'profile' : page)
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
  show('profile', true)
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
  window.addEventListener('popstate', syncLocation)
  window.addEventListener('hashchange', syncHash)
  window.addEventListener('pageshow', restore)
  document.addEventListener('visibilitychange', checkExpiry)
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  window.removeEventListener('popstate', syncLocation)
  window.removeEventListener('hashchange', syncHash)
  window.removeEventListener('pageshow', restore)
  document.removeEventListener('visibilitychange', checkExpiry)
})
</script>

<template>
  <ElConfigProvider :locale="zhCn">
    <ProfileView v-if="route === 'profile' && session" :session="session" @ended="endSession" />
    <AuthView v-else :key="route + challenge" :page="route === 'register' ? 'register' : 'login'"
      :challenge="challenge" :notice="notice" :has-session="!!session" :identifier="identifier" @login="login" @open="openPage" />
  </ElConfigProvider>
</template>
