<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, request } from './api'
import { modelsPage } from './navigation'
import type { AgentApp, AgentTool, PreviewMessage, PreviewResult } from './agentApps'

const props = defineProps<{ app?: AgentApp; token: string; tools: AgentTool[]; blocked: string; missingModel: boolean }>()
const emit = defineEmits<{ ended: [message: string]; conflict: [] }>()
interface Turn { question: string; result?: PreviewResult; error?: string }
const turns = ref<Turn[]>([])
const input = ref('')
const busy = ref(false)
const log = ref<HTMLElement>()
const composer = ref<HTMLTextAreaElement>()
function scrollLog() {
  void nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight })
}
function recentMessages(question: string): PreviewMessage[] {
  const messages: PreviewMessage[] = [{ role: 'user', content: question }]
  let remaining = 48000 - [...question].length
  for (let i = turns.value.length - 1; i >= 0 && messages.length < 21; i--) {
    const turn = turns.value[i]
    if (!turn.result?.answer || turn.result.error) continue
    const answer = turn.result.answer
    const answerLength = [...answer].length
    const size = [...turn.question].length + answerLength
    if (answerLength > 12000 || size > remaining) break
    remaining -= size
    messages.unshift({ role: 'user', content: turn.question }, { role: 'assistant', content: answer })
  }
  return messages
}
async function send() {
  const question = input.value.trim()
  if (!props.app || props.blocked || busy.value || !question || [...question].length > 12000) return
  const messages = recentMessages(question)
  const turn = ref<Turn>({ question })
  turns.value.push(turn.value)
  input.value = ''
  busy.value = true
  scrollLog()
  try {
    turn.value.result = await request<PreviewResult>('/agent-apps/' + encodeURIComponent(props.app.id) + '/preview',
      'POST', { revision: props.app.revision, messages }, props.token, undefined, 140000)
  } catch (e) {
    const failure = e as ApiError
    if (failure.status === 401) emit('ended', '登录已过期，请重新登录。')
    else if (failure.code === 'DRAFT_REVISION_CONFLICT') emit('conflict')
    turn.value.error = failure.message
    input.value = question
  } finally {
    busy.value = false
    scrollLog()
    await nextTick()
    composer.value?.focus({ preventScroll: true })
  }
}
function keydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  void send()
}
function clear() {
  turns.value = []
  input.value = ''
  composer.value?.focus()
}
const boundToolNames: Record<string, string> = { search_knowledge: '知识库检索', read_skill: '读取 Skill', read_file: '读取参考文件' }
function toolName(id: string) {
  return boundToolNames[id] || props.tools.find(tool => tool.id === id)?.name || id
}
</script>
<template>
  <aside class="details-card compute-card preview" aria-labelledby="preview-title">
    <div class="preview-heading">
      <h2 id="preview-title" tabindex="-1">调试与预览</h2>
      <button type="button" class="text-button" :disabled="busy || (!turns.length && !input)" @click="clear">清空对话</button>
    </div>
    <div ref="log" role="log" aria-label="预览对话记录" aria-live="polite" class="transcript" tabindex="0">
      <div v-if="!turns.length" class="empty-chat"><strong>试着问 Agent 一个问题</strong>
        <p>对话中可以查看模型回复和每次工具调用的结果。</p></div>
      <article v-for="(turn, index) in turns" :key="index" class="exchange">
        <div class="message user-message"><strong>你</strong><p>{{ turn.question }}</p></div>
        <div class="message assistant-message"><strong>Agent</strong>
          <p v-if="turn.result?.answer">{{ turn.result.answer }}</p>
          <p v-if="turn.error || turn.result?.error" class="failed">{{ turn.error || turn.result?.error }}</p>
          <p v-else-if="!turn.result" class="subtle">正在生成回复…</p>
          <details v-for="(call, number) in turn.result?.trace" :key="number" class="trace">
            <summary>{{ toolName(call.tool) }} · {{ call.ok ? '调用成功' : '调用失败' }}</summary>
            <dl><dt>调用参数</dt><dd><pre>{{ JSON.stringify(call.arguments, null, 2) }}</pre></dd>
              <dt>返回结果</dt><dd><pre>{{ typeof call.result === 'string' ? call.result : JSON.stringify(call.result, null, 2) }}</pre></dd></dl>
          </details>
        </div>
      </article>
    </div>
    <form class="composer" @submit.prevent="send">
      <label for="preview-question" class="sr-only">给 Agent 发消息</label>
      <textarea id="preview-question" ref="composer" v-model="input" rows="3" :disabled="busy || !!blocked"
        placeholder="给 Agent 发消息…" aria-describedby="preview-hint" @keydown="keydown"></textarea>
      <div class="composer-footer">
        <small id="preview-hint">{{ blocked || ([...input.trim()].length > 12000 ? '每条消息最多 12000 个字符。' : 'Enter 发送，Shift + Enter 换行') }}
          <a v-if="missingModel" :href="'/' + modelsPage">模型管理</a>
        </small>
        <ElButton type="primary" native-type="submit" :loading="busy" :disabled="!!blocked || !input.trim() || [...input.trim()].length > 12000">发送</ElButton>
      </div>
    </form>
  </aside>
</template>
<style scoped>
.preview { display: flex; flex-direction: column; align-self: start; min-width: 0; }
.preview-heading,.composer-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.preview-heading { margin-bottom: 14px; }
.preview-heading button:disabled { color: var(--muted); opacity: .65; }
.transcript { min-height: 16rem; height: clamp(17rem, 43vh, 36rem); overflow-y: auto; padding: 12px; border: 1px solid var(--line); border-radius: 9px; background: #f6f9fc; }
.empty-chat { min-height: 100%; display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; gap: 6px; }
.empty-chat strong { font-size: 1rem; }
.empty-chat p,.composer small { color: var(--muted); font-size: .8rem; line-height: 1.6; }
.exchange { display: grid; gap: 10px; margin-bottom: 14px; }
.exchange:last-child { margin-bottom: 0; }
.message { max-width: 96%; min-width: 0; padding: 9px 12px; border: 1px solid var(--line); border-radius: 10px; background: white; font-size: .9rem; line-height: 1.65; overflow-wrap: anywhere; }
.message strong { display: block; font-size: .74rem; margin-bottom: 2px; color: var(--muted); }
.message p { white-space: pre-wrap; }
.user-message { justify-self: end; background: #eaf3ff; }
.assistant-message { justify-self: start; }
.failed { color: #982c28; }
.trace { margin-top: 8px; font-size: .8rem; }
.trace summary { cursor: pointer; color: var(--link); }
.trace dl { margin-top: 6px; }
.trace pre { max-height: 15rem; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; margin: 3px 0 6px; padding: 6px; background: #f6f9fc; }
.composer { margin-top: 14px; display: grid; gap: 9px; }
.composer textarea { width: 100%; padding: 11px; font: inherit; line-height: 1.55; resize: vertical; border: 1px solid var(--line); border-radius: 8px; color: var(--ink); }
.composer small a { display: inline-block; }
</style>
