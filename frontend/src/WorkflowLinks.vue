<script setup lang="ts">
import { computed, ref } from 'vue'
import { edgeKey, type Edge, type FlowNode, type Graph, type Branch } from './workflowGraph'
const props=defineProps<{node:FlowNode;graph:Graph;disabled:boolean}>()
const emit=defineEmits<{connect:[edge:Edge];remove:[edge:Edge];select:[edge:Edge]}>()
const target=ref(''),branch=ref<Branch>('true')
const related=computed(()=>props.graph.edges.filter(e=>e.source===props.node.id || e.target===props.node.id))
const name=(id:string)=>props.graph.nodes.find(n=>n.id===id)?.label || id
function add(){if(target.value){emit('connect',{source:props.node.id,target:target.value,branch:props.node.type==='condition'?branch.value:null});target.value=''}}
</script>
<template>
  <section class="wf-panel links-panel"><h3>节点连线</h3>
    <ul v-if="related.length"><li v-for="e in related" :key="edgeKey(e)"><button type="button" class="text-button" :aria-label="'编辑连线 '+e.source+' 到 '+e.target" @click="emit('select',e)">{{ name(e.source) }}{{ e.branch==='true'?'（真）':e.branch==='false'?'（假）':'' }} → {{ name(e.target) }}</button>
      <button type="button" class="text-button wf-remove" :aria-label="'删除连线 '+e.source+' 到 '+e.target" :disabled="disabled" @click="emit('remove',e)">删除</button></li></ul>
    <p v-else class="wf-muted">此节点尚未连接。</p>
    <div v-if="node.type!=='output'" class="link-creation">
      <select v-if="node.type==='condition'" v-model="branch" aria-label="分支路径" :disabled="disabled"><option value="true">真</option><option value="false">假</option></select>
      <select v-model="target" aria-label="下游节点" :disabled="disabled">
        <option value="">选择下游节点</option><option v-for="n in graph.nodes.filter(n=>n.id!==node.id && n.type!=='input')" :key="n.id" :value="n.id">{{ n.label }} · {{ n.id }}</option>
      </select>
      <button type="button" class="text-button" :disabled="!target || disabled" @click="add">连接</button>
    </div>
  </section>
</template>
<style scoped>
.links-panel h3{margin:0;font-size:.9rem}.links-panel ul{list-style:none;padding:0;margin:8px 0}.links-panel li,.link-creation{display:flex;gap:6px;align-items:center;justify-content:space-between}.links-panel li{font-size:.81rem;border-bottom:1px solid var(--line);padding:4px 0}.links-panel li span{overflow-wrap:anywhere}.link-creation{margin-top:8px}.link-creation select{flex:1;min-width:0;max-width:100%;font:inherit;font-size:.8rem;padding:7px 3px;border:1px solid var(--line);border-radius:5px}.link-creation button,.links-panel li button{flex:none;font-size:.8rem}
</style>
