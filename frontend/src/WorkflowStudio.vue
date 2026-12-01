<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import { ApiError, request } from './api'
import { moment } from './dateFormat'
import WorkflowCanvas from './WorkflowCanvas.vue'
import WorkflowNodeForm from './WorkflowNodeForm.vue'
import WorkflowRunDetails from './WorkflowRunDetails.vue'
import WorkflowLinks from './WorkflowLinks.vue'
import { decodeCanvasItem, encodeCanvasItem, exportWorkflow, importWorkflow, maxFileBytes, type CanvasItem } from './workflowExchange'
import { edgeKey, emptyGraph, makeNode, nodeKinds, readValue, showValue, type Catalog, type Edge, type FlowNode, type Graph, type Issue, type NodeKind, type Point, type Run, type RunSummary, type SavedGraph } from './workflowGraph'

const props=defineProps<{appId:string;token:string;name?:string}>()
const emit=defineEmits<{ended:[message:string]}>()
const base='/workflows/'+encodeURIComponent(props.appId)
const graph=ref<Graph>(emptyGraph()), revision=ref(0), saved=ref('')
const catalog=ref<Catalog>(),catalogError=ref('')
const textGraph=computed(()=>JSON.stringify(graph.value))
const dirty=computed(()=>!!revision.value && textGraph.value!==saved.value)
const busy=ref(''),error=ref(''),message=ref(''),conflict=ref(false)
const selected=ref(''),noteId=ref(''),selectedEdge=ref('')
const node=computed(()=>graph.value.nodes.find(n=>n.id===selected.value))
const note=computed(()=>graph.value.annotations.find(n=>n.id===noteId.value))
const edge=computed(()=>graph.value.edges.find(e=>edgeKey(e)===selectedEdge.value))
const panel=ref<'config'|'check'|'test'|'history'>('config')
const canvas=ref<InstanceType<typeof WorkflowCanvas>>(), nodeForm=ref<InstanceType<typeof WorkflowNodeForm>>()
const side=ref<HTMLElement>()
function revealPanel(){if(window.matchMedia('(max-width:720px)').matches)void nextTick(()=>side.value?.scrollIntoView({block:'start'}))}
const issues=ref<Issue[]>([]), checked=ref(''), inputs=ref<Record<string,string>>(Object.create(null))
const inputNodes=computed(()=>graph.value.nodes.filter(n=>n.type==='input'))
const validNow=computed(()=>!!checked.value && checked.value===textGraph.value)
const currentIssues=computed(()=>validNow.value?issues.value:[])
const history=ref<RunSummary[]>([]),historyBusy=ref(false),historyError=ref(''),historyCursor=ref<string|null>(null)
const result=ref<Run>(),historyDetail=ref<Run>(),inspectedRun=ref<Run>()
let requestSeq=0
const marks=computed(()=>{
  const run=inspectedRun.value
  return !dirty.value&&run?.revision===revision.value?Object.fromEntries(run.steps.map(s=>[s.node_id,s.status])):{}
})
const nodeError=computed(()=>{
  if(!node.value || marks.value[node.value.id]!=='failed')return ''
  return inspectedRun.value?.steps.find(step=>step.node_id===node.value?.id)?.error || ''
})
function openTest(){panel.value='test';inspectedRun.value=result.value;revealPanel()}
const undoStack=ref<string[]>([]),redoStack=ref<string[]>([])
let lastGroup='',lastEdit=0
function remember(change:()=>void,group=''){
  if(busy.value||!revision.value)return
  const before=textGraph.value,now=Date.now()
  change()
  if(before===textGraph.value)return
  if(!group||lastGroup!==group||now-lastEdit>900){undoStack.value.push(before);if(undoStack.value.length>35)undoStack.value.shift()}
  lastGroup=group;lastEdit=now;redoStack.value=[];message.value='';error.value=''
}
function undo(redo=false){
  if(busy.value)return
  const src=redo?redoStack:undoStack,dest=redo?undoStack:redoStack
  const next=src.value.pop()
  if(next){dest.value.push(textGraph.value);graph.value=JSON.parse(next);lastGroup='';message.value=''}
}
function report(e:unknown){
  const err=e as ApiError
  if(err.status===401)emit('ended','登录已过期，请重新登录。')
  if(err.code==='WORKFLOW_REVISION_CONFLICT')conflict.value=true
  return err.message
}
function accept(value:SavedGraph){
  graph.value={nodes:value.nodes,edges:value.edges,annotations:value.annotations??[]}
  revision.value=value.revision;saved.value=textGraph.value;conflict.value=false
}
async function resources(){
  catalogError.value=''
  try{catalog.value=await request<Catalog>(base+'/catalog','GET',undefined,props.token)}
  catch(e){catalogError.value=report(e)}
}
async function load(){
  if(busy.value)return
  busy.value='读取';error.value=''
  try {accept(await request<SavedGraph>(base+'/graph','GET',undefined,props.token));clearSelection();checked.value='';undoStack.value=[];redoStack.value=[];await nextTick();canvas.value?.fit()}
  catch(e){error.value=report(e)}finally{busy.value=''}
}
function select(id:string){selected.value=id;noteId.value='';selectedEdge.value='';panel.value='config'}
function selectNote(id:string){select('');noteId.value=id}
function selectEdge(e:Edge){select('');selectedEdge.value=edgeKey(e)}
function clearSelection(){selected.value='';noteId.value='';selectedEdge.value=''}
const clamp=(v:number)=>Math.round(Math.max(-100000,Math.min(100000,v)))
function freePoint(point:Point){
  let p={x:clamp(point.x),y:clamp(point.y)}
  const items=[...graph.value.nodes,...graph.value.annotations]
  while(items.some(n=>Math.abs(n.x-p.x)<50 && Math.abs(n.y-p.y)<48) && p.x<99600 && p.y<99600) p={x:p.x+48,y:p.y+58}
  return p
}
function add(type:NodeKind,point:Point){
  if(graph.value.nodes.length>=64){error.value='每个工作流最多包含 64 个节点。';return}
  const n=makeNode(type,freePoint(point),graph.value)
  remember(()=>graph.value.nodes.push(n));select(n.id);void nextTick(()=>canvas.value?.reveal(n))
}
function annotate(point:Point){
  if(graph.value.annotations.length>=64){error.value='每个工作流最多包含 64 条注释。';return}
  let i=1;while(graph.value.annotations.some(a=>a.id==='note_'+i))i++
  const id='note_'+i
  remember(()=>graph.value.annotations.push({id,...freePoint(point),text:''}));selectNote(id)
  void nextTick(()=>document.getElementById('workflow-note')?.focus({preventScroll:true}))
}
function locate(id:string,field=''){
  const target=graph.value.nodes.find(n=>n.id===id)
  if(!target)return
  select(id);void nextTick(()=>{canvas.value?.focusPoint(target);if(field==='edges')document.querySelector<HTMLElement>('.link-creation select')?.focus();else if(field)nodeForm.value?.focusField(field)})
}
function changeNode(n:FlowNode){
  const i=graph.value.nodes.findIndex(row=>row.id===n.id)
  if(i>=0)remember(()=>{graph.value.nodes[i]=n},'config-'+n.id)
}
function move(kind:'node'|'note',id:string,p:Point){
  const row=(kind==='node'?graph.value.nodes:graph.value.annotations).find(n=>n.id===id)
  if(row)remember(()=>{row.x=clamp(p.x);row.y=clamp(p.y)},'move-'+kind+id)
}
function connect(e:Edge){
  if(graph.value.edges.length>=256){error.value='每个工作流最多包含 256 条连线。';return}
  if(graph.value.edges.some(row=>edgeKey(row)===edgeKey(e))){message.value='这两个端口已连接。';return}
  remember(()=>graph.value.edges.push(e))
}
function rewire(original:Edge, replacement:Edge){
  if(edgeKey(original)===edgeKey(replacement))return
  if(replacement.source===replacement.target || graph.value.edges.some(e=>edgeKey(e)===edgeKey(replacement))){
    error.value='请选择不同的目标节点，并避免重复连线。';return
  }
  const i=graph.value.edges.findIndex(e=>edgeKey(e)===edgeKey(original))
  if(i>=0){remember(()=>{graph.value.edges[i]=replacement});selectEdge(replacement)}
}
function changeEdgeTarget(event:Event){
  if(edge.value)rewire(edge.value,{...edge.value,target:(event.target as HTMLSelectElement).value})
}
function removeEdge(e:Edge){remember(()=>{graph.value.edges=graph.value.edges.filter(row=>edgeKey(row)!==edgeKey(e))});selectedEdge.value=''}
function remove(){
  if(node.value){const id=node.value.id;remember(()=>{graph.value.nodes=graph.value.nodes.filter(n=>n.id!==id);graph.value.edges=graph.value.edges.filter(e=>e.source!==id&&e.target!==id)})}
  else if(note.value){const id=note.value.id;remember(()=>{graph.value.annotations=graph.value.annotations.filter(n=>n.id!==id)})}
  else if(edge.value)removeEdge(edge.value)
  clearSelection()
}
function noteText(e:Event){const item=note.value;if(item)remember(()=>{item.text=(e.target as HTMLTextAreaElement).value},'note-'+item.id)}
async function persist(){
  if(!dirty.value)return
  accept(await request<SavedGraph>(base+'/graph','PUT',{revision:revision.value,...graph.value},props.token))
}
async function save(){
  if(busy.value||!dirty.value||conflict.value)return
  busy.value='保存';error.value=''
  try{await persist();message.value='画布已保存。'}catch(e){error.value=report(e)}finally{busy.value=''}
}
async function validate(){
  const data=await request<{valid:boolean;issues:Issue[]}>(base+'/validate','POST',graph.value,props.token)
  issues.value=data.issues;checked.value=textGraph.value
  return data.valid
}
async function check(){
  if(busy.value)return
  panel.value='check';busy.value='检查';error.value='';revealPanel()
  try{await validate()}catch(e){error.value=report(e)}finally{busy.value=''}
}
async function run(){
  if(busy.value||conflict.value)return
  busy.value='运行';error.value='';message.value='';result.value=undefined
  try {
    if(!await validate()){panel.value='check';return}
    await persist()
    const values:Record<string,unknown>=Object.create(null)
    for(const n of inputNodes.value){
      const key=String(n.config.key),raw=inputs.value[key]
      if(raw!==undefined && raw!=='')values[key]=readValue(raw)
    }
    result.value=await request<Run>(base+'/runs','POST',{revision:revision.value,inputs:values},props.token,undefined,180000)
    inspectedRun.value=result.value
    panel.value='test'
  } catch(e){error.value=report(e)}finally{busy.value=''}
}
async function loadHistory(older=false){
  if(older && (historyBusy.value || !historyCursor.value))return
  const seq=++requestSeq
  const query=new URLSearchParams({limit:'20'})
  if(older && historyCursor.value)query.set('cursor',historyCursor.value)
  historyError.value=''
  historyBusy.value=true
  try {
    const data=await request<{items:RunSummary[];next_cursor:string|null}>(base+'/runs?'+query,'GET',undefined,props.token)
    if(seq!==requestSeq)return
    history.value=older?[...history.value,...data.items]:data.items
    historyCursor.value=data.next_cursor
  } catch(e){if(seq===requestSeq)historyError.value=report(e)}
  finally{if(seq===requestSeq)historyBusy.value=false}
}
function openHistory(){
  panel.value='history'
  historyDetail.value=undefined
  revealPanel()
  void loadHistory()
}
function backToHistory(){
  const id=historyDetail.value?.id
  historyDetail.value=undefined
  historyError.value=''
  requestSeq++
  window.clearTimeout(pollTimer)
  void nextTick(()=>{if(id) document.getElementById('wf-run-'+id)?.focus()})
}
let pollTimer:number|undefined
async function readRun(id:string,refresh=false){
  window.clearTimeout(pollTimer)
  const seq=++requestSeq
  historyError.value=''
  historyBusy.value=!refresh
  try {
    const data=await request<Run>(base+'/runs/'+encodeURIComponent(id),'GET',undefined,props.token)
    if(seq!==requestSeq)return
    historyDetail.value=data
    inspectedRun.value=data
    const summary=history.value.find(row=>row.id===id)
    if(summary)Object.assign(summary,{status:data.status,finished_at:data.finished_at,error:data.error})
    if(data.status==='running') {
      pollTimer=window.setTimeout(()=>{
        if(seq===requestSeq && panel.value==='history' && historyDetail.value?.id===id) void readRun(id,true)
      },2500)
    }
  }
  catch(e){if(seq===requestSeq)historyError.value=report(e)}
  finally{if(seq===requestSeq)historyBusy.value=false}
}
const localClip = ref('')
const fileInput = ref<HTMLInputElement>()
const clipboardType = 'application/x-icosp-workflow-item'
function editing(target:EventTarget|null) {
  return target instanceof Element && !!target.closest('input,textarea,select,[contenteditable]:not([contenteditable=false]),[role=dialog]')
}
function selectableItem():CanvasItem | undefined {
  if (node.value) return {kind:'node',value:node.value}
  if (note.value) return {kind:'note',value:note.value}
}
function copyItem(event?:ClipboardEvent) {
  const item = selectableItem()
  if (!item || editing(event?.target ?? null) || ask.value || busy.value) return
  if (event && window.getSelection()?.toString()) return
  try {
    localClip.value = encodeCanvasItem(item)
    if (event?.clipboardData) {
      event.clipboardData.setData(clipboardType,localClip.value)
      event.clipboardData.setData('text/plain',localClip.value)
      event.preventDefault()
    }
    error.value=''
    message.value = item.kind === 'node' ? '已复制节点。' : '已复制注释。'
  } catch (err) { error.value=report(err) }
}
function copyFromMenu() {
  copyItem()
  if (localClip.value && !error.value) document.execCommand('copy')
}
function pasteItem(raw:string,point?:Point) {
  if (ask.value || busy.value || !revision.value) return
  try {
    const item = decodeCanvasItem(raw)
    const location = point ? {x:clamp(point.x),y:clamp(point.y)} : freePoint({
      x:(node.value ?? note.value ?? item.value).x+32, y:(node.value ?? note.value ?? item.value).y+32,
    })
    if (item.kind === 'note') {
      if (graph.value.annotations.length >= 64) throw new Error('每个工作流最多包含 64 条注释。')
      let i=1
      while (graph.value.annotations.some(a=>a.id==='note_'+i)) i++
      const copy={...item.value,...location,id:'note_'+i}
      remember(()=>graph.value.annotations.push(copy))
      selectNote(copy.id)
    } else {
      if (graph.value.nodes.length >= 64) throw new Error('每个工作流最多包含 64 个节点。')
      const source=item.value
      const copy={...source,...location,id:makeNode(source.type,location,graph.value).id}
      if (copy.type==='input' && graph.value.nodes.some(n=>n.type==='input' && n.config.key===copy.config.key)) {
        let i=1
        while (graph.value.nodes.some(n=>n.type==='input' && n.config.key==='input_'+i)) i++
        copy.config.key='input_'+i
      }
      remember(()=>graph.value.nodes.push(copy))
      select(copy.id)
    }
    localClip.value=raw
    void nextTick(()=>canvas.value?.reveal(location))
  } catch (err) { error.value=report(err) }
}
function pasteFromClipboard(event:ClipboardEvent) {
  if (editing(event.target) || ask.value || busy.value) return
  const raw=event.clipboardData?.getData(clipboardType) || event.clipboardData?.getData('text/plain')
  if (raw && !raw.includes('"icosp.workflow.item"')) return
  if (raw || localClip.value) {
    event.preventDefault()
    pasteItem(raw || localClip.value)
  }
}
async function readFile(event:Event) {
  const control=event.target as HTMLInputElement
  const file=control.files?.[0]
  control.value=''
  if (!file || busy.value || !revision.value) return
  try {
    if (file.size > maxFileBytes) throw new Error('文件超过 512 KB。')
    const imported=importWorkflow(await file.text())
    if (busy.value || ask.value) return
    remember(()=>{graph.value=imported})
    clearSelection()
    checked.value=''
    panel.value='config'
    error.value=''
    message.value='已导入画布，可撤销或保存。'
    await nextTick()
    canvas.value?.fit()
  } catch (err) { error.value=report(err) }
}
const ask=ref(false)
let proceedLater:(()=>void)|undefined
const reloading=ref(false)
function reloadLatest(){if(dirty.value){reloading.value=true;ask.value=true}else void load()}
function beforeLeave(proceed:()=>void){reloading.value=false;if(busy.value==='保存'||busy.value==='运行')return;if(!dirty.value){proceed();return}proceedLater=proceed;ask.value=true}
function discard(){ask.value=false;if(reloading.value){reloading.value=false;void load();return}saved.value=textGraph.value;const proceed=proceedLater;proceedLater=undefined;proceed?.()}
function shortcuts(event:KeyboardEvent){
  if(editing(event.target) || ask.value || busy.value)return
  const isUndo=(event.metaKey||event.ctrlKey) && event.key.toLowerCase()==='z'
  if(isUndo){event.preventDefault();undo(event.shiftKey)}
  else if((event.key==='Delete'||event.key==='Backspace') && (event.target as Element)?.closest('.flow-viewport')){
    if(node.value||note.value||edge.value){event.preventDefault();remove()}
  }
}
function guard(event:BeforeUnloadEvent){if(dirty.value){event.preventDefault();event.returnValue=''}}
function exportGraph(){
  try {
    const url=URL.createObjectURL(new Blob([exportWorkflow(graph.value)],{type:'application/json'}))
    const a=document.createElement('a')
    a.href=url
    a.download='workflow-'+props.appId+'.json'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
    error.value=''
  } catch (err) { error.value=report(err) }
}
defineExpose({beforeLeave,isDirty:()=>dirty.value})
onMounted(()=>{void load();void resources();window.addEventListener('beforeunload',guard);window.addEventListener('keydown',shortcuts);window.addEventListener('copy',copyItem);window.addEventListener('paste',pasteFromClipboard)})
onBeforeUnmount(()=>{requestSeq++;window.clearTimeout(pollTimer);window.removeEventListener('beforeunload',guard);window.removeEventListener('keydown',shortcuts);window.removeEventListener('copy',copyItem);window.removeEventListener('paste',pasteFromClipboard)})
</script>
<template>
  <section class="workflow-studio" aria-label="工作流编排器">
    <input ref="fileInput" type="file" accept=".json,application/json" aria-label="导入工作流 JSON" hidden @change="readFile">
    <header class="wf-top">
      <div class="wf-heading">
        <h1>{{ name || '工作流编排' }}</h1><small v-if="revision" role="status">{{ busy ? '正在'+busy+'…' : dirty ? '有未保存的修改' : '已保存 · 版本 '+revision }}</small>
      </div>
      <div class="wf-actions">
        <button type="button" :disabled="!!busy || !revision" :aria-pressed="panel==='history'" @click="openHistory">运行历史</button>
        <button type="button" :disabled="!!busy || !revision" :aria-pressed="panel==='check'" @click="check">检查清单</button>
        <button type="button" :disabled="!!busy || !revision" :aria-pressed="panel==='test'" @click="openTest">▷ 测试运行</button>
        <ElButton type="primary" :loading="busy==='保存'" :disabled="!!busy || !dirty || conflict" @click="save">保存画布</ElButton>
      </div>
    </header>
    <p v-if="error" role="alert" class="wf-banner error">{{ error }}
      <button v-if="!revision" type="button" class="text-button" @click="load">重新加载</button>
      <template v-if="conflict"><button type="button" class="text-button" @click="exportGraph">下载本地草稿</button>
        <button type="button" class="text-button" @click="reloadLatest">重新载入服务器版本</button></template>
    </p>
    <p v-else-if="message" role="status" class="wf-banner">{{ message }}</p>
    <p v-if="!revision && busy" class="directory-empty" role="status">正在载入画布…</p>
    <div v-if="revision" class="wf-layout">
      <div class="wf-canvas-pane">
        <div class="wf-canvas-bar"><strong>编排画布</strong><small>{{ graph.nodes.length }} 个节点 · {{ graph.edges.length }} 条连线</small>
          <div><button v-if="node||note||edge" class="wf-mobile-inspect" type="button" @click="panel='config';revealPanel()">编辑所选项</button><button type="button" :disabled="!!busy||!undoStack.length" @click="undo()">撤销</button><button type="button" :disabled="!!busy||!redoStack.length" @click="undo(true)">重做</button></div>
        </div>
        <WorkflowCanvas ref="canvas" :graph="graph" :selected="selected" :selected-note="noteId" :selected-edge="selectedEdge"
          :errors="currentIssues.flatMap(i=>i.node_id?[i.node_id]:[])" :marks="marks" :disabled="!!busy" :can-paste="!!localClip"
          @select="select" @note="selectNote" @edge="selectEdge" @deselect="clearSelection" @add="add" @annotate="annotate" @connect="connect" @rewire="rewire" @move="move" @run="openTest" @copy="copyFromMenu" @paste="p=>pasteItem(localClip,p)" @export="exportGraph" @import="fileInput?.click()" @remove="remove"/>
      </div>
      <aside ref="side" class="wf-side" aria-label="工作流侧栏">
        <nav v-if="panel!=='config'" class="wf-panel-switch"><button type="button" @click="panel='config'">‹ 返回配置</button></nav>
        <template v-if="panel==='config'">
          <p v-if="catalogError" class="wf-error wf-panel">{{ catalogError }} <button class="text-button" type="button" @click="resources">重试资源目录</button></p>
          <template v-if="node">
            <p v-if="nodeError" role="alert" class="wf-error wf-panel">节点运行失败：{{ nodeError }}</p>
            <WorkflowNodeForm :key="node.id" ref="nodeForm" :node="node" :graph="graph" :catalog="catalog" :issues="currentIssues.filter(i=>i.node_id===node?.id)" :disabled="!!busy" @change="changeNode" @remove="remove"/>
            <WorkflowLinks :key="node.id" :node="node" :graph="graph" :disabled="!!busy" @connect="connect" @remove="removeEdge" @select="selectEdge"/>
          </template>
          <section v-else-if="note" class="wf-panel"><header class="panel-header"><h2>注释</h2><button type="button" class="text-button wf-remove" :disabled="!!busy" @click="remove">删除注释</button></header>
            <label class="wf-field">注释内容<textarea id="workflow-note" :value="note.text" rows="6" maxlength="4000" :disabled="!!busy" @input="noteText"></textarea></label>
          </section>
          <section v-else-if="edge" class="wf-panel"><h2>连线</h2><p class="edge-info">{{ edge.source }} → {{ edge.target }}</p>
            <div class="wf-fields"><label>目标节点<select :value="edge.target" :disabled="!!busy" @change="changeEdgeTarget">
              <option v-for="n in graph.nodes.filter(n=>n.type!=='input'&&n.id!==edge?.source)" :key="n.id" :value="n.id">{{ n.label }} · {{ n.id }}</option>
            </select></label></div>
            <small v-if="edge.branch">条件{{ edge.branch==='true'?'成立':'不成立' }}</small>
            <button type="button" class="text-button wf-remove" :disabled="!!busy" @click="remove">删除此连线</button>
          </section>
          <section v-else class="wf-panel"><h2>节点目录</h2>
            <p class="wf-muted">{{ graph.nodes.length ? '选择一个节点查看和编辑配置。' : '从画布左上方添加节点，连接端口以确定执行顺序。' }}</p>
            <div class="node-index"><button v-for="n in graph.nodes" :key="n.id" type="button" @click="locate(n.id)">
              <span :style="{background:nodeKinds[n.type]?.color}">{{ nodeKinds[n.type]?.icon || '?' }}</span><strong>{{ n.label || n.id }}</strong><small>{{ n.id }}</small></button>
            </div>
          </section>
        </template>
        <section v-else-if="panel==='check'" class="wf-panel"><header class="panel-header"><h2>检查清单</h2><button type="button" class="text-button" :disabled="!!busy" @click="check">重新检查</button></header>
          <p v-if="busy==='检查'" role="status">正在检查工作流…</p>
          <p v-else-if="validNow && !issues.length" role="status" class="wf-ok">检查通过，可以测试运行。</p>
          <p v-else-if="checked && !validNow" class="wf-muted">画布已更新，请重新检查。</p>
          <ul v-if="currentIssues.length" class="issue-list"><li v-for="(item,i) in currentIssues" :key="i">
            <button v-if="item.node_id" type="button" @click="locate(item.node_id,item.field)"><strong>{{ graph.nodes.find(n=>n.id===item.node_id)?.label || item.node_id }}</strong><span>{{ item.message }}</span></button>
            <p v-else>{{ item.message }}</p>
          </li></ul>
        </section>
        <section v-else-if="panel==='test'" class="wf-panel"><h2>测试运行</h2>
          <form class="wf-fields test-form" @submit.prevent="run">
            <label v-for="n in inputNodes" :key="n.id">{{ n.config.key || n.id }} {{ n.config.required===false?'（选填）':'（必填）' }}
              <textarea v-model="inputs[String(n.config.key)]" rows="2" :disabled="!!busy" :placeholder="n.config.default===undefined?'输入文本或 JSON':'默认值：'+showValue(n.config.default)"></textarea>
            </label>
            <ElButton type="primary" native-type="submit" :disabled="!!busy || conflict" :loading="busy==='运行'">{{ dirty?'保存并运行':'开始运行' }}</ElButton>
          </form>
          <WorkflowRunDetails v-if="result" :run="result" :can-locate="result.revision===revision && !dirty" @locate="locate"/>
        </section>
        <section v-else class="wf-panel"><header class="panel-header"><h2>运行历史</h2><button type="button" class="text-button" :disabled="historyBusy" @click="historyDetail?backToHistory():openHistory()">{{ historyDetail?'返回列表':'刷新' }}</button></header>
          <p v-if="historyError" class="wf-error" role="alert">{{ historyError }}</p><p v-if="historyBusy && !history.length && !historyDetail" class="wf-muted" role="status">正在读取记录…</p>
          <WorkflowRunDetails v-else-if="historyDetail" :run="historyDetail" :can-locate="historyDetail.revision===revision && !dirty" @locate="locate"/>
          <div v-else-if="history.length" class="run-history"><button v-for="row in history" :key="row.id" :id="'wf-run-'+row.id" type="button" @click="readRun(row.id)">
            <strong>{{ row.status==='succeeded'?'运行成功':row.status==='failed'?'运行失败':'运行中' }}</strong><small>版本 {{ row.revision }} · {{ moment(row.created_at) }}</small></button></div>
          <p v-else-if="!historyError" class="wf-muted">暂无运行记录。</p>
          <button v-if="!historyDetail && historyCursor" type="button" class="text-button wf-older" :disabled="historyBusy" @click="loadHistory(true)">{{ historyBusy?'正在读取…':'更早记录' }}</button>
        </section>
      </aside>
    </div>
  </section>
  <ElDialog v-model="ask" title="放弃未保存的画布修改？" width="min(420px,92vw)" align-center>
    <p>节点、连线和注释将恢复为服务器最近保存的版本。</p>
    <template #footer><ElButton @click="ask=false">继续编辑</ElButton><ElButton @click="discard">放弃本地修改</ElButton></template>
  </ElDialog>
</template>
<style>
.workflow-studio {--wf-line:#d6dfeb;color:var(--ink);min-width:0;}
.wf-top,.wf-actions,.wf-canvas-bar,.panel-header,.wf-heading {display:flex;align-items:center;gap:9px}.wf-top{justify-content:space-between;flex-wrap:wrap;margin-bottom:14px}.wf-heading{align-items:baseline;flex-wrap:wrap}.wf-heading a{width:100%;color:var(--link);font-size:.8rem}.wf-heading h1{font-size:clamp(1.35rem,2.5vw,2rem);margin:0;overflow-wrap:anywhere}.wf-heading small,.wf-canvas-bar small,.wf-muted,.wf-panel small{color:var(--muted);font-size:.79rem;line-height:1.55}
.wf-actions {flex-wrap:wrap}.wf-actions>button:not(.el-button),.wf-canvas-bar button,.wf-panel-switch button{background:white;color:var(--ink);border:1px solid var(--wf-line);border-radius:6px;padding:7px 10px;font-size:.82rem;min-height:34px}.wf-actions button[aria-pressed=true]{color:var(--link);border-color:#87aee9;background:#edf4ff}.workflow-studio button:disabled{opacity:.52;cursor:default}.wf-actions .el-button{min-height:34px}
.wf-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(240px,29%);gap:0;border:1px solid var(--wf-line);border-radius:12px;background:white;overflow:hidden;min-width:0;box-shadow:0 5px 19px #17335b0e}.wf-canvas-pane{min-width:0}.wf-canvas-bar{height:44px;padding:7px 12px;border-bottom:1px solid var(--wf-line);gap:10px}.wf-canvas-bar strong{font-size:.85rem}.wf-canvas-bar div{margin-left:auto;display:flex;gap:3px}.wf-canvas-bar button,.wf-panel-switch button{border:0;min-height:25px;padding:4px 6px;color:var(--link)}
.wf-mobile-inspect{display:none}.wf-side{border-left:1px solid var(--wf-line);overflow:auto;min-width:0;max-height:calc(clamp(480px,68vh,840px) + 44px);background:white}.wf-panel{padding:16px;min-width:0}.wf-panel+.wf-panel{border-top:1px solid var(--wf-line)}.wf-panel h2,.wf-panel h3 {margin:0;font-size:1rem}.wf-panel h2+p,.wf-panel h2+.wf-fields{margin-top:12px}.panel-header{justify-content:space-between;margin-bottom:12px}.panel-header small{display:block;margin-bottom:3px}.wf-panel .text-button{font-size:.8rem}.wf-remove{color:#a33d38}.wf-panel .wf-error,.wf-error{color:#a23530;font-size:.83rem;line-height:1.5}
.wf-fields{border:0;padding:0;margin:0;display:grid;gap:12px;min-width:0}.wf-fields label,.wf-field{display:grid;gap:5px;font-size:.83rem;font-weight:610}.wf-fields small{font-weight:400}.wf-fields input:not([type=checkbox]),.wf-fields textarea,.wf-fields select,.wf-field textarea{box-sizing:border-box;width:100%;min-width:0;min-height:34px;border:1px solid #bdcada;border-radius:6px;padding:7px 9px;color:var(--ink);background:white;font-weight:400;font-family:inherit;font-size:.85rem;line-height:1.5}.wf-fields textarea,.wf-field textarea{resize:vertical}.wf-fields .wf-check{display:flex;gap:7px;align-items:center}.wf-fields .wf-check input{margin:0}.ref-picker{display:flex;gap:5px;flex-wrap:wrap}.ref-picker small{width:100%}.ref-picker button{font:inherit;font-size:.76rem;color:var(--link);background:#eef4fc;border:1px solid #d5e2f1;border-radius:5px;padding:3px 6px}
.wf-banner{background:#f2f7ff;padding:8px 12px;margin:0 0 10px;border-radius:7px;font-size:.85rem}.wf-banner.error{background:#fff0ee;color:#97352c}.wf-ok{color:#176544;font-size:.85rem}.wf-panel-switch{padding:8px 12px 0}.wf-panel-switch+.wf-panel{padding-top:9px}.wf-panel .edge-info{overflow-wrap:anywhere;margin:8px 0}
.node-index,.wf-older{margin-top:10px}.run-history{display:grid;gap:6px;margin-top:12px}.node-index button,.run-history button,.issue-list button{display:flex;align-items:center;gap:7px;border:1px solid var(--wf-line);border-radius:6px;padding:7px;background:white;color:var(--ink);text-align:left;min-width:0;font-size:.82rem}.node-index span{border-radius:4px;padding:3px 5px;color:white;font-weight:700}.node-index strong,.node-index small{min-width:0;overflow-wrap:anywhere}.node-index small{margin-left:auto}.run-history button,.issue-list button{display:grid;gap:4px;width:100%}.issue-list{padding:0;list-style:none;margin:8px 0;display:grid;gap:6px}.issue-list li{border-left:3px solid #bf5549;padding-left:6px;font-size:.82rem}.issue-list button{border:0;background:#fff5f2}.test-form{margin:13px 0}.run-history button:hover,.node-index button:hover{background:#f0f5fd}
@media(max-width:1050px){.wf-layout{grid-template-columns:minmax(0,1fr) 240px}}
@media(max-width:720px){.wf-mobile-inspect{display:inline-block}.wf-layout{grid-template-columns:minmax(0,1fr)}.wf-side{border-left:0;border-top:1px solid var(--wf-line);max-height:none}.wf-top{align-items:flex-start}.wf-actions{gap:4px}.wf-actions>button:not(.el-button){padding:6px}.wf-canvas-bar{gap:5px}.wf-panel{padding:13px}.wf-heading h1{font-size:1.35rem}}
</style>
