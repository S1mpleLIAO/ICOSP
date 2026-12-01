<script setup lang="ts">
import { moment } from './dateFormat'
import type { Run } from './workflowGraph'
defineProps<{ run: Run; canLocate: boolean }>()
const emit=defineEmits<{locate:[id:string]}>()
const statusText:Record<string,string>={pending:'等待中',succeeded:'成功',failed:'失败',skipped:'已跳过',running:'运行中',unknown:'未记录'}
function duration(ms:number) {
  return ms<1000 ? ms+' 毫秒' : (ms/1000).toLocaleString('zh-CN',{maximumFractionDigits:2})+' 秒'
}
const format=(v:unknown)=>v===undefined?'—':JSON.stringify(v,null,2)
</script>
<template>
  <section class="run-details" aria-label="运行详情">
    <div class="run-title"><strong>{{ run.status==='running'?'运行中':'运行'+statusText[run.status] }}</strong><small>版本 {{ run.revision }}</small></div>
    <small>{{ moment(run.created_at) }}</small>
    <p v-if="!canLocate" class="wf-muted">此记录来自先前的画布版本。</p>
    <p v-if="run.error" role="alert" class="wf-error">{{ run.error }}</p>
    <div v-if="run.status==='succeeded'"><h3>最终输出</h3><pre>{{ format(run.output) }}</pre></div>
    <details><summary>测试输入</summary><pre>{{ format(run.inputs) }}</pre></details>
    <h3>节点执行记录</h3>
    <details v-for="step in run.steps" :key="step.node_id" class="step" :open="step.status==='failed'">
      <summary><span>{{ step.label || step.node_id }}</span><small :class="step.status">{{ statusText[step.status] }}</small></summary>
      <small>{{ step.node_id }}</small>
      <dl v-if="step.started_at || step.finished_at" class="step-times">
        <template v-if="step.started_at"><dt>开始</dt><dd><time :datetime="step.started_at">{{ moment(step.started_at) }}</time></dd></template>
        <template v-if="step.finished_at"><dt>{{ step.interrupted?'确认中断':'结束' }}</dt><dd><time :datetime="step.finished_at">{{ moment(step.finished_at) }}</time></dd></template>
        <template v-if="step.duration_ms!=null || step.interrupted"><dt>耗时</dt><dd>{{ step.duration_ms!=null?duration(step.duration_ms):'实际耗时未知' }}</dd></template>
      </dl>
      <p v-if="step.error" class="wf-error">{{ step.error }}</p>
      <template v-if="['running','succeeded','failed'].includes(step.status)"><h4>输入</h4><pre>{{ format(step.input) }}</pre></template>
      <template v-if="step.status==='succeeded'"><h4>输出</h4><pre>{{ format(step.output) }}</pre></template>
      <button v-if="canLocate" type="button" class="text-button" @click="emit('locate',step.node_id)">定位节点</button>
    </details>
  </section>
</template>
<style scoped>
.run-details { display:grid;gap:9px;min-width:0; }.run-details h3,.run-details h4 { margin:8px 0 4px;font-size:.84rem; }.run-details small{color:var(--muted);font-size:.74rem}
.run-title,.step summary {display:flex;justify-content:space-between;align-items:center;gap:7px;}.run-details pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:17rem;overflow:auto;background:#f0f4f8;padding:8px;border-radius:5px;margin:4px 0;font:.77rem/1.55 ui-monospace,monospace;}
.run-details details {border-top:1px solid var(--line);padding:7px 0}.run-details summary{cursor:pointer;font-size:.85rem;}.step summary>span{overflow-wrap:anywhere;min-width:0}.step summary>span:before{content:'▸';padding-right:5px}.step[open] summary>span:before{content:'▾'}.step .succeeded{color:#176544}.step .failed{color:#aa3431}.step summary small{flex:none}.step .running{color:#195baf}.step-times{display:grid;grid-template-columns:max-content 1fr;gap:3px 9px;margin:7px 0;font-size:.76rem}.step-times dt{color:var(--muted)}.step-times dd{margin:0}
</style>
