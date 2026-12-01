<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'

export interface TrialTool { id: string; name: string; schema: Record<string, unknown> }
const props = defineProps<{ token: string; tool: TrialTool }>()
const emit = defineEmits<{ close: []; ended: [message: string] }>()
const shown = computed({ get: () => true, set: (value: boolean) => { if (!value) emit('close') } })
const input = ref('{}')
const result = ref('')
const problem = ref('')
const busy = ref(false)
async function run() {
  if (busy.value) return
  problem.value = result.value = ''
  let args
  try {
    args = JSON.parse(input.value)
    if (args === null || Array.isArray(args) || typeof args !== 'object') throw new Error()
  } catch {
    problem.value = '参数须为 JSON 对象，无参数时填写 {}。'
    return
  }
  busy.value = true
  try {
    const response = await request<{result:unknown}>('/agent-tools/' + encodeURIComponent(props.tool.id) + '/test',
      'POST', { arguments:args }, props.token, undefined, 330000)
    result.value = JSON.stringify(response.result, null, 2)
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) emit('ended','登录已过期，请重新登录。')
    problem.value = error instanceof Error ? error.message : '工具调用失败。'
  } finally { busy.value = false }
}
</script>
<template>
  <ElDialog v-model="shown" :title="'测试工具 · ' + tool.name" width="min(660px,94vw)" align-center
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <form class="trial" @submit.prevent="run">
      <details><summary>查看参数定义</summary><pre>{{ JSON.stringify(tool.schema, null, 2) }}</pre></details>
      <label for="trial-args">调用参数（JSON）</label>
      <textarea id="trial-args" v-model="input" rows="5" spellcheck="false" :disabled="busy"/>
      <p v-if="problem" role="alert" class="notice negative">{{ problem }}</p>
      <section v-if="result" aria-live="polite"><h3>返回结果</h3><pre>{{ result }}</pre></section>
      <div class="trial-actions"><ElButton :disabled="busy" @click="emit('close')">关闭</ElButton><ElButton native-type="submit" :loading="busy" type="primary">运行工具</ElButton></div>
    </form>
  </ElDialog>
</template>
<style scoped>
.trial {display:grid;gap:12px}.trial summary {cursor:pointer;color:var(--link)}.trial label,.trial h3 {font-size:.9rem;font-weight:650;margin:0}
.trial textarea,.trial pre {width:100%;box-sizing:border-box;font: .86rem/1.6 ui-monospace,monospace;color:var(--ink);border:1px solid var(--line);border-radius:8px;background:#f8fafc;padding:10px;overflow:auto}
.trial pre {max-height:32vh;white-space:pre-wrap;overflow-wrap:anywhere}.trial-actions {display:flex;justify-content:flex-end}
</style>
