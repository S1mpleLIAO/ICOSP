<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import AuthView from './AuthView.vue'
import ProfileView from './ProfileView.vue'
import { consumeChallenge, readSession, storeSession, type Session } from './api'

const session = ref(readSession())
const challenge = ref(consumeChallenge())
const notice = ref('')
let timer: ReturnType<typeof setTimeout> | undefined

function endSession(message = '') {
  storeSession(null)
  session.value = null
  notice.value = message
}
function login(value: Session) {
  challenge.value = ''
  storeSession(value)
  session.value = value
  notice.value = ''
}
function syncLocation() {
  const value = consumeChallenge()
  if (value) challenge.value = value
}
function checkExpiry() {
  clearTimeout(timer)
  if (!session.value) return
  const remaining = Date.parse(session.value.expires_at) - Date.now()
  if (remaining <= 0 || !Number.isFinite(remaining)) endSession('登录已过期，请重新登录。')
  else timer = setTimeout(checkExpiry, Math.min(remaining, 2_147_000_000))
}
watch(session, checkExpiry, { immediate: true })
onMounted(() => {
  window.addEventListener('hashchange', syncLocation)
  document.addEventListener('visibilitychange', checkExpiry)
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  window.removeEventListener('hashchange', syncLocation)
  document.removeEventListener('visibilitychange', checkExpiry)
})
</script>

<template>
  <ElConfigProvider :locale="zhCn">
    <AuthView v-if="!session || challenge" :key="challenge" :challenge="challenge" :notice="notice"
      :has-session="!!session" @login="login" @close-challenge="challenge = ''" />
    <ProfileView v-else :session="session" @ended="endSession" />
  </ElConfigProvider>
</template>
