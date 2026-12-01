<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'
import { ElButton } from 'element-plus'
import Field from './Field.vue'
import BrandMark from './BrandMark.vue'
import SiliconStack from './SiliconStack.vue'
import { ApiError, request, type Session } from './api'

const props = defineProps<{ page: 'login' | 'register'; challenge: string; notice: string; hasSession: boolean; identifier: string }>()
const emit = defineEmits<{ login: [Session]; open: [page: 'login' | 'register' | 'profile', identifier?: string] }>()
type Mode = 'login' | 'request' | 'sent' | 'register' | 'created'
const mode = ref<Mode>(props.challenge ? 'register' : props.page === 'register' ? 'request' : 'login')
const form = reactive({ identifier: props.identifier, password: '', email: '', username: '', display_name: '' })
const token = ref(props.challenge)
const busy = ref(false)
const errors = ref<Record<string, string>>({})
const feedback = ref(props.notice)
const failed = ref(false)
const titleRef = ref<HTMLElement>()
let active = true
onBeforeUnmount(() => { active = false })
const screens = {
  login: ['登录账户', '使用用户名或邮箱登录 ICOSP。', '登录'],
  request: ['注册账户', '验证邮箱后，即可设置用户名和密码。', '发送注册链接'],
  sent: ['查收注册邮件', '', '返回登录'],
  register: ['设置账户', '设置登录凭据，完成 ICOSP 账户注册。', '完成注册'],
  created: ['账户已创建', '现在可以使用用户名或邮箱登录。', '前往登录'],
}
const screen = computed(() => screens[mode.value])
function navigate(next: Mode) {
  mode.value = next
  errors.value = {}
  feedback.value = ''
  failed.value = false
  form.password = ''
  nextTick(() => titleRef.value?.focus())
}
function leaveRegistration() {
  emit('open', props.hasSession ? 'profile' : 'login', form.identifier)
}
function follow(event: MouseEvent, page: 'login' | 'register') {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  if (!busy.value) emit('open', page, form.identifier)
}
function validate() {
  const result: Record<string, string> = {}
  if (mode.value === 'login') {
    if (!form.identifier.trim()) result.identifier = '请输入用户名或邮箱。'
    if (!form.password) result.password = '请输入密码。'
  } else if (mode.value === 'request') {
    if (!form.email.trim() || (document.getElementById('email') as HTMLInputElement)?.validity.typeMismatch)
      result.email = '请输入有效的邮箱地址。'
  } else if (mode.value === 'register') {
    if (!/^[A-Za-z0-9_]{3,32}$/.test(form.username.trim())) result.username = '请使用 3 至 32 个字母、数字或下划线。'
    const nameLength = [...form.display_name.trim()].length
    if (nameLength === 0 || nameLength > 80) result.display_name = '请输入 1 至 80 个字符的昵称。'
    const length = [...form.password].length
    if (length < 15 || length > 128) result.password = '密码长度须为 15 至 128 个字符。'
  }
  errors.value = result
  const first = Object.keys(result)[0]
  if (first) nextTick(() => document.getElementById(first)?.focus())
  return !first
}
async function submit() {
  if (busy.value || !validate()) return
  busy.value = true
  feedback.value = ''
  try {
    if (mode.value === 'login') {
      const session = await request<Session>('/auth/sessions', 'POST', {identifier: form.identifier.trim(), password: form.password})
      if (active) emit('login', session)
    } else if (mode.value === 'request') {
      await request('/auth/registration-requests', 'POST', {email: form.email.trim()})
      if (active) navigate('sent')
    } else if (mode.value === 'register') {
      await request('/auth/registrations', 'POST', {
        challenge_token: token.value, username: form.username.trim(), password: form.password, display_name: form.display_name.trim(),
      })
      if (active) {
        token.value = ''
        form.identifier = form.username.trim()
        navigate('created')
      }
    }
  } catch (e) {
    if (!active) return
    const error = e as ApiError
    if (error.field && error.field in form) {
      errors.value = { [error.field]: error.message }
      nextTick(() => document.getElementById(error.field)?.focus())
    } else {
      feedback.value = mode.value === 'login' && error.status === 401 ? '用户名、邮箱或密码有误，请重新输入。' : error.message
      failed.value = true
    }
  } finally { busy.value = false }
}
</script>

<template>
  <div class="auth-page" :class="{ 'registration-page': page === 'register' }">
    <header class="masthead">
      <div class="brand-stack"><div class="wordmark"><BrandMark/> ICOSP</div><span>账户中心</span></div>
    </header>
    <main class="auth-layout">
      <aside class="identity-panel" aria-label="智算运营调度系统">
        <div class="identity-content">
          <p class="product-title">智算运营<span>调度系统</span></p>
          <p class="english-title" lang="en">Intelligent Computing Operations<br>&amp; Scheduling Platform</p>
        </div>
        <SiliconStack/>
      </aside>
      <section class="auth-surface glass">
        <div class="auth-inner">
        <div v-if="mode === 'sent' || mode === 'created'" class="result-symbol" aria-hidden="true">{{ mode === 'sent' ? '✉' : '✓' }}</div>
        <h1 ref="titleRef" tabindex="-1">{{ screen[0] }}</h1>
        <p v-if="mode === 'sent'" class="lead">若 <strong>{{ form.email.trim() }}</strong> 可以注册，你将收到一封验证邮件。请打开邮件中的链接继续。</p>
        <p v-else class="lead">{{ screen[1] }}</p>
        <ol v-if="mode === 'request' || mode === 'register'" class="steps" aria-label="注册进度">
          <li :class="{ current: mode === 'request' }" :aria-current="mode === 'request' ? 'step' : undefined"><i>{{ mode === 'register' ? '✓' : '1' }}</i>验证邮箱</li>
          <li :class="{ current: mode === 'register' }" :aria-current="mode === 'register' ? 'step' : undefined"><i>2</i>设置账户</li>
        </ol>
        <p v-if="feedback" :role="failed ? 'alert' : 'status'" class="notice" :class="{ negative: failed }">{{ feedback }}</p>
        <template v-if="mode === 'sent' || mode === 'created'">
          <ElButton type="primary" class="primary wide" @click="leaveRegistration">{{ hasSession ? '返回个人资料' : screen[2] }}</ElButton>
          <p v-if="mode === 'sent'" class="auth-switch">邮箱填写有误？ <button type="button" class="text-button" @click="navigate('request')">修改邮箱</button></p>
        </template>
        <form v-else novalidate @submit.prevent="submit" @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()">
          <fieldset :disabled="busy">
            <template v-if="mode === 'login'">
              <Field name="identifier" label="用户名或邮箱" v-model="form.identifier" required autocomplete="username" placeholder="输入用户名或邮箱" :error="errors.identifier"/>
              <Field name="password" label="密码" type="password" v-model="form.password" required autocomplete="current-password" placeholder="输入密码" :error="errors.password"/>
            </template>
            <Field v-else-if="mode === 'request'" name="email" label="邮箱" type="email" v-model="form.email" required autocomplete="email" placeholder="name@example.com" :error="errors.email"/>
            <template v-else>
              <Field name="username" label="用户名" v-model="form.username" required autocomplete="username" hint="3 至 32 个字母、数字或下划线" :error="errors.username"/>
              <Field name="display_name" label="昵称" v-model="form.display_name" required autocomplete="nickname" :error="errors.display_name"/>
              <Field name="password" label="密码" type="password" v-model="form.password" required autocomplete="new-password" hint="15 至 128 个字符" :error="errors.password"/>
            </template>
          </fieldset>
          <ElButton native-type="submit" type="primary" class="primary wide" :loading="busy">{{ screen[2] }}</ElButton>
        </form>
        <div v-if="mode === 'login'" class="registration-entry">
          <div class="or-divider"><span>首次使用 ICOSP？</span></div>
          <a href="/register" class="alternate wide" @click="follow($event, 'register')">注册账户<span class="arrow" aria-hidden="true">↗</span></a>
        </div>
        <div v-else-if="mode === 'register' || mode === 'request'" class="auth-switch">
          <template v-if="hasSession"><button type="button" class="text-button" :disabled="busy" @click="leaveRegistration">返回个人资料</button></template>
          <template v-else>已有账户？ <a href="/login" class="text-button" @click="follow($event, 'login')">返回登录</a></template>
          <template v-if="mode === 'register'"> · <button type="button" class="text-button" :disabled="busy" @click="navigate('request')">重新获取链接</button></template>
        </div>
      </div>
    </section>
    </main>
  </div>
</template>
