<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue'
import { ElButton } from 'element-plus'
import AuthShell from './AuthShell.vue'
import Field from './Field.vue'
import { ApiError, request } from './api'
const props = defineProps<{ page: 'forgot-password' | 'reset-password'; challenge: string; workspace?: boolean; email?: string | null }>()
const emit = defineEmits<{ ended: [message: string] }>()
const reset = props.page === 'reset-password' && !!props.challenge
const sent = ref(false)
const email = ref(props.email || '')
const password = ref('')
const confirmation = ref('')
const field = ref('')
const error = ref('')
const busy = ref(false)
let active = true
onBeforeUnmount(() => { active = false })
function fail(name: string, message: string) {
  field.value = name
  error.value = message
  nextTick(() => document.getElementById(name)?.focus())
}
async function send() {
  if (busy.value) return
  error.value = field.value = ''
  if (!reset && (!email.value.trim() || (document.getElementById('email') as HTMLInputElement).validity.typeMismatch))
    return fail('email','请输入有效的邮箱。')
  if (reset && ([...password.value].length < 15 || [...password.value].length > 128)) return fail('new_password','新密码须为 15 至 128 个字符。')
  if (reset && confirmation.value !== password.value) return fail('confirm','两次输入的新密码不一致。')
  busy.value = true
  try {
    if (reset) {
      await request('/auth/password-resets','POST',{challenge_token:props.challenge,new_password:password.value})
      if (active) emit('ended','密码已重置，请使用新密码登录。')
    } else {
      await request('/auth/password-reset-requests','POST',{email:email.value.trim()})
      if (active) sent.value = true
    }
  } catch (e) {
    const failure = e as ApiError
    if (active) fail(failure.field || '', failure.message)
  } finally { busy.value = false }
}
</script>
<template>
  <component :is="workspace ? 'section' : AuthShell" :class="workspace ? 'auth-inner details-card recovery-card' : undefined">
        <h1>{{ sent ? '查收重置邮件' : reset ? '重置密码' : '找回密码' }}</h1>
        <p v-if="sent" class="lead" role="status">如果 <strong>{{ email.trim() }}</strong> 已绑定可用账户，你将收到密码重置邮件。</p>
        <p v-else class="lead">{{ reset ? '为你的账户设置新密码。' : page === 'reset-password' ? '请重新打开邮件中的完整链接，或在此申请新的重置邮件。' : '输入账户已验证的邮箱，获取重置链接。' }}</p>
        <p v-if="workspace && !props.email && !reset && !sent" class="notice">当前账户未绑定邮箱。如需修改本人的密码，请前往个人管理。</p>
        <p v-if="error && !['email','new_password','confirm'].includes(field)" class="notice negative" role="alert">{{ error }}</p>
        <form v-if="!sent" novalidate @submit.prevent="send">
          <fieldset :disabled="busy">
            <Field v-if="!reset" name="email" label="邮箱" type="email" autocomplete="email" required v-model="email" placeholder="name@example.com" :error="field === 'email' ? error : ''"/>
            <template v-else>
              <Field name="new_password" label="新密码" type="password" autocomplete="new-password" required v-model="password" hint="15 至 128 个字符" :error="field === 'new_password' ? error : ''"/>
              <Field name="confirm" label="确认新密码" type="password" autocomplete="new-password" required v-model="confirmation" :error="field === 'confirm' ? error : ''"/>
            </template>
          </fieldset>
          <ElButton class="primary wide" type="primary" native-type="submit" :loading="busy">{{ reset ? '重置密码' : '发送重置链接' }}</ElButton>
        </form>
        <div class="auth-switch"><a :href="workspace ? '/profile' : '/login'" class="text-button">{{ workspace ? '返回个人管理' : '返回登录' }}</a>
          <template v-if="reset || sent"> · <a href="/forgot-password" class="text-button">重新申请链接</a></template></div>
  </component>
</template>
