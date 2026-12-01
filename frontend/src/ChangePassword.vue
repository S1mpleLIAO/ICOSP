<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import Field from './Field.vue'
import { ApiError, request } from './api'
const props = defineProps<{ token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const open = ref(false)
const current = ref('')
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const field = ref('')
const message = ref('')
function reset() {
  current.value = password.value = confirm.value = message.value = field.value = ''
}
function fail(name: string, text: string) {
  field.value = name
  message.value = text
  nextTick(() => document.getElementById(name)?.focus())
}
async function save() {
  if (busy.value) return
  field.value = message.value = ''
  if (!current.value) return fail('current_password', '请输入当前密码。')
  if ([...password.value].length < 15 || [...password.value].length > 128) return fail('new_password', '新密码须为 15 至 128 个字符。')
  if (confirm.value !== password.value) return fail('repeat_password', '两次输入的新密码不一致。')
  busy.value = true
  try {
    await request('/me/password','POST',{current_password:current.value,new_password:password.value},props.token)
    reset()
    emit('ended','密码已修改，请使用新密码重新登录。')
  } catch (e) {
    const error = e as ApiError
    if (error.status === 401 && ['SESSION_INVALID','KEY_INVALID'].includes(error.code)) emit('ended','登录已过期，请重新登录。')
    else if (error.code === 'REAUTH_FAILED') fail('current_password',error.message)
    else fail(error.field === 'old_password' ? 'current_password' : error.field || '',error.message)
  } finally { busy.value = false }
}
</script>

<template>
  <div class="account-security"><h3>账户安全</h3><ElButton @click="open = true">修改密码</ElButton></div>
  <ElDialog v-model="open" title="修改密码" width="min(430px, 94vw)" align-center
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @closed="reset">
    <p class="dialog-hint">修改成功后，需要使用新密码重新登录。</p>
    <form id="change-password-form" novalidate @submit.prevent="save">
      <fieldset class="dialog-fields" :disabled="busy">
        <Field name="current_password" label="当前密码" type="password" v-model="current" required autocomplete="current-password" :error="field === 'current_password' ? message : ''"/>
        <Field name="new_password" label="新密码" type="password" v-model="password" required autocomplete="new-password" hint="15 至 128 个字符" :error="field === 'new_password' ? message : ''"/>
        <Field name="repeat_password" label="确认新密码" type="password" v-model="confirm" required autocomplete="new-password" :error="field === 'repeat_password' ? message : ''"/>
      </fieldset>
      <p v-if="message && !['current_password','new_password','repeat_password'].includes(field)" role="alert" class="notice negative">{{ message }}</p>
    </form>
    <template #footer><ElButton :disabled="busy" @click="open = false">取消</ElButton>
      <ElButton native-type="submit" form="change-password-form" type="primary" :loading="busy">确认修改</ElButton></template>
  </ElDialog>
</template>
