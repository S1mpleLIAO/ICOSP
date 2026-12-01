<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { edgeKey, nodeKinds, nodeMeta, type Branch, type Edge, type FlowNode, type Graph, type NodeKind, type Point } from './workflowGraph'
const props = defineProps<{ graph: Graph; selected: string; selectedNote: string; selectedEdge: string; errors: string[]; marks: Record<string,string>; disabled: boolean; canPaste:boolean }>()
const emit = defineEmits<{ select: [id: string]; note: [id: string]; edge: [edge: Edge]; deselect: []; add: [kind: NodeKind, point: Point]; annotate: [point: Point]; connect: [edge: Edge]; rewire: [original:Edge, replacement:Edge]; move: [kind: 'node'|'note', id: string, point: Point]; run: []; copy: []; paste:[point:Point]; export:[]; import:[]; remove: [] }>()
const viewport = ref<HTMLElement>()
const zoom = ref(1), tx = ref(48), ty = ref(66)
const menu = ref<{type:'context'|'palette'; left:number; top:number; world:Point}>()
const wire = ref<{id:string; branch:Branch; end:Point; old?:Edge}>()
let drag: { kind:'pan'|'node'|'note'|'wire'; id:string; start:Point; original:Point; pointer:number; moved:boolean } | undefined
const nodes = computed(() => new Map(props.graph.nodes.map(n => [n.id,n])))
const w = 174, h = 70
function local(x:number,y:number) { const r=viewport.value!.getBoundingClientRect(); return {x:x-r.left,y:y-r.top} }
function world(p:Point) { return {x:Math.round((p.x-tx.value)/zoom.value), y:Math.round((p.y-ty.value)/zoom.value)} }
function port(n:FlowNode,b:Branch=null) { return {x:n.x+w,y:n.y+(n.type==='condition' ? (b==='false'?51:21) : h/2)} }
function path(a:Point,b:Point) {
  const dx=Math.max(36,Math.min(140,Math.abs(b.x-a.x)*.48))
  return 'M '+a.x+' '+a.y+' C '+(a.x+dx)+' '+a.y+', '+(b.x-dx)+' '+b.y+', '+b.x+' '+b.y
}
const paths = computed(() => props.graph.edges.flatMap(e=>{
  const a=nodes.value.get(e.source), b=nodes.value.get(e.target)
  return a && b ? [{edge:e,key:edgeKey(e),d:path(port(a,e.branch),{x:b.x,y:b.y+h/2})}] : []
}))
const pendingPath = computed(() => {
  const a=wire.value && nodes.value.get(wire.value.id)
  return a && wire.value ? path(port(a,wire.value.branch),wire.value.end) : ''
})
function center():Point { return world({x:(viewport.value?.clientWidth ?? 500)/2-w/2, y:(viewport.value?.clientHeight ?? 380)*.4}) }
function focusPoint(p:Point) {
  if (!viewport.value) return
  tx.value=viewport.value.clientWidth/2-(p.x+w/2)*zoom.value
  ty.value=viewport.value.clientHeight*.41-(p.y+h/2)*zoom.value
}
function fit() {
  const items=[...props.graph.nodes,...props.graph.annotations]
  if (!viewport.value || !items.length) {zoom.value=1;tx.value=48;ty.value=66;return}
  const left=Math.min(...items.map(n=>n.x)), top=Math.min(...items.map(n=>n.y))
  const right=Math.max(...items.map(n=>n.x+195)),bottom=Math.max(...items.map(n=>n.y+95))
  zoom.value=Math.min(1.1,Math.max(.15,Math.min((viewport.value.clientWidth-64)/(right-left),(viewport.value.clientHeight-110)/(bottom-top))))
  tx.value=(viewport.value.clientWidth-(right-left)*zoom.value)/2-left*zoom.value
  ty.value=(viewport.value.clientHeight-(bottom-top)*zoom.value)/2-top*zoom.value
}
function scale(factor:number, anchor?:Point) {
  if (!viewport.value) return
  const p=anchor ?? {x:viewport.value.clientWidth/2,y:viewport.value.clientHeight/2}
  const z=Math.min(2,Math.max(.15,zoom.value*factor))
  tx.value=p.x-(p.x-tx.value)*z/zoom.value; ty.value=p.y-(p.y-ty.value)*z/zoom.value;zoom.value=z
}
function wheel(e:WheelEvent) {
  menu.value=undefined
  if (e.ctrlKey || e.metaKey) scale(e.deltaY < 0 ? 1.1 : 1/1.1,local(e.clientX,e.clientY))
  else {tx.value-=e.shiftKey?e.deltaY:e.deltaX;ty.value-=e.shiftKey?0:e.deltaY}
}
function openMenu(type:'context'|'palette',e?:MouseEvent) {
  if (props.disabled) return
  wire.value=undefined
  viewport.value?.focus({preventScroll:true})
  const el=viewport.value!, p=e?local(e.clientX,e.clientY):{x:16,y:48}
  const selectedNode=nodes.value.get(props.selected)
  const spot=selectedNode ? {x:selectedNode.x+w+74,y:selectedNode.y} : center()
  menu.value={type, left:Math.max(4,Math.min(p.x,el.clientWidth-210)), top:Math.max(4,Math.min(p.y,el.clientHeight-(type==='palette'?356:265))), world:e?world(p):spot}
}
function contextItem(kind:'node'|'note',id:string,e:MouseEvent) {
  if (kind === 'node') emit('select',id)
  else emit('note',id)
  openMenu('context',e)
}
function pasteHere() {
  const point = menu.value?.world
  dismiss()
  if (point) emit('paste',point)
}
function startPaletteDrag(e:DragEvent,type:NodeKind){
  if(props.disabled || !e.dataTransfer)return
  e.dataTransfer.effectAllowed='copy'
  e.dataTransfer.setData('application/x-icosp-node',type)
}
function dropNode(e:DragEvent){
  if(props.disabled)return
  const kind=e.dataTransfer?.getData('application/x-icosp-node')
  if(!kind || !Object.hasOwn(nodeKinds,kind))return
  e.preventDefault()
  menu.value=undefined
  emit('add',kind as NodeKind,world(local(e.clientX,e.clientY)))
}
function insert(type:NodeKind|'note') {
  const p=menu.value?.world ?? center()
  menu.value=undefined
  if(type==='note') emit('annotate',p);else emit('add',type,p)
}
function begin(e:PointerEvent, kind:'pan'|'node'|'note'|'wire', id='', original:Point={x:tx.value,y:ty.value}) {
  if (e.button!==0 || (props.disabled && kind!=='pan')) return
  menu.value=undefined
  viewport.value?.focus({preventScroll:true})
  if(kind==='pan') { wire.value=undefined; emit('deselect') }
  if(kind==='node') emit('select',id)
  if(kind==='note') emit('note',id)
  drag={kind,id,start:{x:e.clientX,y:e.clientY},original:{...original},pointer:e.pointerId,moved:false}
  viewport.value?.setPointerCapture(e.pointerId)
}
function startWire(node:FlowNode,branch:Branch,e?:PointerEvent,old?:Edge) {
  if(props.disabled || (e && e.button!==0)) return
  const p=port(node,branch)
  wire.value={id:node.id,branch,end:old&&e?world(local(e.clientX,e.clientY)):{x:p.x+28,y:p.y},old}
  if(e) begin(e,'wire',node.id,p)
}
function finishWire(id:string) {
  if(!wire.value) return
  if(id!==wire.value.id && nodes.value.get(id)?.type!=='input'){
    const replacement={source:wire.value.id,target:id,branch:wire.value.branch}
    if(wire.value.old)emit('rewire',wire.value.old,replacement)
    else emit('connect',replacement)
  }
  wire.value=undefined
}
function motion(e:PointerEvent) {
  if(wire.value) wire.value.end=world(local(e.clientX,e.clientY))
  if(!drag || drag.pointer!==e.pointerId) return
  const dx=e.clientX-drag.start.x,dy=e.clientY-drag.start.y
  if(Math.abs(dx)+Math.abs(dy)>4)drag.moved=true
  if(!drag.moved)return
  if(drag.kind==='pan'){tx.value=drag.original.x+dx;ty.value=drag.original.y+dy}
  else if(drag.kind!=='wire')emit('move',drag.kind,drag.id,{x:Math.round(drag.original.x+dx/zoom.value),y:Math.round(drag.original.y+dy/zoom.value)})
}
function release(e:PointerEvent) {
  if(!drag || drag.pointer!==e.pointerId)return
  if(drag.kind==='wire' && e.type!=='pointercancel'){
    const target=document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-input]')
    const card=drag.moved ? document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-node]') : undefined
    const id=target?.dataset.input || card?.dataset.node
    if(id && (drag.moved || id!==wire.value?.id)) finishWire(id)
    else if(drag.moved)wire.value=undefined
  }
  if(e.type==='pointercancel')wire.value=undefined
  drag=undefined
  if(viewport.value?.hasPointerCapture(e.pointerId)) viewport.value.releasePointerCapture(e.pointerId)
}
function nodeKey(e:KeyboardEvent, kind:'node'|'note', id:string, p:Point) {
  if(e.target!==e.currentTarget || props.disabled)return
  if(e.key==='Enter'||e.key===' '){e.preventDefault();if(kind==='node')emit('select',id);else emit('note',id)}
  const arrows:Record<string,Point>={ArrowLeft:{x:-10,y:0},ArrowRight:{x:10,y:0},ArrowUp:{x:0,y:-10},ArrowDown:{x:0,y:10}}
  const shift=arrows[e.key]
  if(shift){e.preventDefault();emit('move',kind,id,{x:p.x+shift.x,y:p.y+shift.y})}
}
function dismiss(){menu.value=undefined;wire.value=undefined}
function reveal(p:Point){
  const v=viewport.value
  if(v && (p.x*zoom.value+tx.value<12 || p.y*zoom.value+ty.value<40 || (p.x+w)*zoom.value+tx.value>v.clientWidth-12 || (p.y+h)*zoom.value+ty.value>v.clientHeight-42))focusPoint(p)
}
defineExpose({fit,focusPoint,center,reveal})
function outside(e:PointerEvent){
  if(menu.value && !(e.target as Element)?.closest('.canvas-menu,.canvas-controls')) menu.value=undefined
}
function escape(e:KeyboardEvent){if(e.key==='Escape')dismiss()}
onMounted(()=>{void nextTick(fit);document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape)})
onBeforeUnmount(()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape)})
</script>
<template>
  <section ref="viewport" class="flow-viewport" tabindex="0" aria-label="工作流画布"
    :style="{backgroundPosition:tx+'px '+ty+'px',backgroundSize:(18*zoom)+'px '+(18*zoom)+'px'}"
    @dragover.prevent @drop="dropNode" @contextmenu.prevent="openMenu('context',$event)" @keydown.esc="dismiss" @pointermove="motion" @pointerup="release" @pointercancel="release"
    @pointerdown.self.prevent="begin($event,'pan')" @wheel.prevent="wheel">
    <div class="flow-world" :style="{transform:'translate('+tx+'px,'+ty+'px) scale('+zoom+')'}">
      <svg class="flow-wires" aria-label="节点连线">
        <g v-for="p in paths" :key="p.key">
          <path :d="p.d" class="edge-line" :class="{active:selectedEdge===p.key}"/>
          <path :d="p.d" class="edge-hit" @pointerdown.stop @click.stop="emit('edge',p.edge)"><title>{{ p.edge.source }} → {{ p.edge.target }}</title></path>
          <circle v-if="selectedEdge===p.key && !disabled" class="edge-handle" r="6"
            :cx="nodes.get(p.edge.target)!.x-20" :cy="nodes.get(p.edge.target)!.y+h/2"
            @pointerdown.stop.prevent="startWire(nodes.get(p.edge.source)!,p.edge.branch??null,$event,p.edge)"><title>拖动以更换目标节点</title></circle>
        </g>
        <path v-if="pendingPath" :d="pendingPath" class="edge-preview"/>
      </svg>
      <div v-for="note in graph.annotations" :key="note.id" class="canvas-note" role="button" tabindex="0" :aria-label="'编辑注释 '+note.text"
        :class="{chosen:selectedNote===note.id}" :style="{left:note.x+'px',top:note.y+'px'}"
        @contextmenu.stop.prevent="contextItem('note',note.id,$event)" @pointerdown.stop.prevent="begin($event,'note',note.id,note)" @keydown="nodeKey($event,'note',note.id,note)">
        <strong>注释</strong><span>{{ note.text || '填写注释…' }}</span>
      </div>
      <div v-for="node in graph.nodes" :key="node.id" class="flow-card" role="group" tabindex="0" :aria-label="'选择节点 '+node.label+' '+node.id+(errors.includes(node.id)||marks[node.id]==='failed'?'，有错误':'')"
        :data-node="node.id" :style="{left:node.x+'px',top:node.y+'px','--node-color':nodeMeta(node.type).color}"
        :class="{chosen:selected===node.id,invalid:errors.includes(node.id)||marks[node.id]==='failed',successful:marks[node.id]==='succeeded'}"
        @contextmenu.stop.prevent="contextItem('node',node.id,$event)" @pointerdown.stop.prevent="begin($event,'node',node.id,node)" @keydown="nodeKey($event,'node',node.id,node)">
        <button v-if="node.type!=='input'" type="button" class="port inbound" :data-input="node.id" :aria-label="'连接到 '+node.id"
          :disabled="disabled" @pointerdown.stop @click.stop="finishWire(node.id)"></button>
        <div class="node-line"><b class="kind-icon">{{ nodeMeta(node.type).icon }}</b><strong>{{ node.label || nodeMeta(node.type).label }}</strong></div>
        <small>{{ node.id }}</small>
        <span v-if="errors.includes(node.id)||marks[node.id]==='failed'" class="node-status bad" title="节点有错误">!</span>
        <span v-else-if="marks[node.id]==='succeeded'" class="node-status ok" title="执行成功">✓</span>
        <span v-else-if="marks[node.id]==='running'" class="node-status live" title="运行中">▶</span>
        <span v-else-if="marks[node.id]==='skipped'" class="node-status" title="已跳过">−</span>
        <template v-if="node.type==='condition'">
          <button v-for="branch in (['true','false'] as const)" :key="branch" type="button" class="port outbound branch-port" :class="branch"
            :disabled="disabled" :aria-label="node.id+' 的'+(branch==='true'?'真':'假')+'分支'" @pointerdown.stop.prevent="startWire(node,branch,$event)" @click.stop="!$event.detail && startWire(node,branch)">{{ branch==='true'?'真':'假' }}</button>
        </template>
        <button v-else-if="node.type!=='output'" type="button" class="port outbound" :disabled="disabled" :aria-label="'从 '+node.id+' 连线'"
          @pointerdown.stop.prevent="startWire(node,null,$event)" @click.stop="!$event.detail && startWire(node,null)"></button>
      </div>
    </div>
    <div class="canvas-controls" @pointerdown.stop>
      <button type="button" :disabled="disabled" @click="openMenu('palette')">＋ 添加节点</button>
      <button type="button" :disabled="disabled" @click="insert('note')">添加注释</button>
      <button type="button" aria-label="画布菜单" title="画布菜单" :disabled="disabled" @click="openMenu('context')">•••</button>
    </div>
    <div v-if="!graph.nodes.length && !graph.annotations.length" class="empty-plane"><strong>从一个输入节点开始</strong>
      <button type="button" :disabled="disabled" @pointerdown.stop @click="insert('input')">添加输入节点</button>
    </div>
    <div class="zoom-controls" @pointerdown.stop>
      <button type="button" aria-label="缩小画布" @click="scale(1/1.2)">−</button><span>{{ Math.round(zoom*100) }}%</span>
      <button type="button" aria-label="放大画布" @click="scale(1.2)">＋</button><button type="button" @click="fit">适应画布</button>
    </div>
    <p v-if="wire" class="wire-hint" role="status">点击目标节点的左侧端口完成连线 <button type="button" @click="dismiss">取消</button></p>
    <div v-if="menu" class="canvas-menu" :style="{left:menu.left+'px',top:menu.top+'px'}" @pointerdown.stop @wheel.stop>
      <template v-if="menu.type==='context'">
        <button type="button" @click="menu.type='palette';menu.top=Math.max(4,Math.min(menu.top,(viewport?.clientHeight ?? 400)-356))">添加节点 <span>›</span></button>
        <button type="button" @click="insert('note')">添加注释</button>
        <button v-if="selected || selectedNote" type="button" @click="dismiss();emit('copy')">复制{{ selected ? '节点' : '注释' }}</button>
        <button type="button" :disabled="!canPaste" @click="pasteHere">粘贴到这里</button>
        <button type="button" @click="dismiss();emit('run')">测试运行</button>
        <div class="menu-divider"></div>
        <button type="button" @click="dismiss();emit('export')">导出应用</button>
        <button type="button" @click="dismiss();emit('import')">导入应用</button>
      </template>
      <template v-else>
        <div class="menu-head"><strong>添加节点</strong><button type="button" aria-label="关闭节点菜单" @click="dismiss">×</button></div>
        <button v-for="(meta,type) in nodeKinds" :key="type" type="button" class="menu-node" draggable="true" @dragstart="startPaletteDrag($event,type)" @click="insert(type)">
          <b class="kind-icon" :style="{'--node-color':meta.color}">{{ meta.icon }}</b><span>{{ meta.label }}<small>{{ meta.hint }}</small></span>
        </button>
      </template>
    </div>
  </section>
</template>
<style scoped>
.flow-viewport { position:relative; isolation:isolate; overflow:hidden; min-width:0; height:clamp(480px,68vh,840px); background-color:#f5f7fa; background-image:radial-gradient(#b9c6d9 1px,transparent 1px); touch-action:none; cursor:grab; }
.flow-viewport:active { cursor:grabbing; }.flow-world { position:absolute; top:0; left:0; width:0; height:0; transform-origin:0 0; }
.flow-wires { position:absolute; inset:0; width:1px; height:1px; overflow:visible; pointer-events:none; }
.edge-line,.edge-preview,.edge-hit { fill:none; stroke:#8d9aaf; stroke-width:2; }.edge-line.active,.edge-preview { stroke:#246cdc; stroke-width:3; }.edge-preview { stroke-dasharray:5 3; }.edge-hit { pointer-events:stroke; stroke:transparent; stroke-width:14; cursor:pointer; }
.edge-handle{pointer-events:all;cursor:crosshair;fill:white;stroke:#276cef;stroke-width:2}
.flow-card { position:absolute; width:174px; height:70px; padding:11px 14px; background:#fff; border:1.6px solid #c6d0de; border-radius:10px; box-shadow:0 3px 8px #192e4c10; cursor:grab; user-select:none; }
.flow-card.chosen,.canvas-note.chosen { outline:2px solid #276cef; outline-offset:1px; }.flow-card.invalid { border-color:#c44a47; }.flow-card.successful { border-color:#48a887; }
.node-line { display:flex; align-items:center; gap:8px; }.node-line strong { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:.88rem; }.kind-icon { flex:none; display:grid; place-items:center; width:23px; height:23px; font:700 .76rem/1 system-ui; border-radius:6px; background:var(--node-color); color:white; }
.flow-card>small { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; margin-top:5px; font-size:.72rem; color:var(--muted); }.node-status { position:absolute; right:7px; top:-8px; border-radius:20px; background:#677584; color:white; font-size:10px; padding:2px 4px; }.node-status.live{background:#195baf}.node-status.bad{background:#ad3434}.node-status.ok{background:#197451}
.port { position:absolute; width:16px; height:16px; padding:0; z-index:2; border:2px solid #7191bc; background:white; border-radius:50%; top:50%; transform:translateY(-50%); cursor:crosshair; }.port:hover,.port:focus-visible { background:#dbe9ff; outline:2px solid #246cdb; }.inbound{left:-9px}.outbound{right:-9px}.branch-port{width:19px;height:19px;font-size:10px;line-height:1}.branch-port.true{top:21px}.branch-port.false{top:51px}
.canvas-note { position:absolute; width:188px; min-height:65px; max-height:130px; overflow:hidden; border:1px solid #e5d890; border-radius:7px; background:#fff5bd; padding:9px 12px; color:#5b4c19; cursor:grab; }.canvas-note strong {display:block;font-size:.7rem;margin-bottom:4px}.canvas-note span {white-space:pre-wrap;overflow-wrap:anywhere;font-size:.82rem}
.canvas-controls,.zoom-controls,.canvas-menu,.wire-hint { position:absolute; z-index:3; background:white; border:1px solid #d6dfeb; border-radius:8px; box-shadow:0 3px 12px #162c4712; }.canvas-controls,.zoom-controls { display:flex; align-items:center; gap:2px; padding:3px; }.canvas-controls{top:12px;left:12px}.zoom-controls{bottom:12px;left:12px}.zoom-controls span{font-size:.74rem;color:var(--muted);min-width:34px;text-align:center}
.canvas-controls button,.zoom-controls button,.canvas-menu button,.wire-hint button,.empty-plane button { border:0; background:white; color:var(--ink); font:inherit; font-size:.8rem; border-radius:5px; padding:7px 8px; }.canvas-controls button:hover,.zoom-controls button:hover,.canvas-menu button:hover{background:#eaf1fc}.empty-plane {position:absolute;left:50%;top:43%;transform:translate(-50%,-50%);display:grid;gap:10px;justify-items:center;color:var(--muted);font-size:.95rem;text-align:center}.empty-plane button{border:1px solid #aac3e5;color:var(--link)}
.menu-divider{border-top:1px solid #dce3ee;margin:4px 6px}.canvas-menu button:disabled{opacity:.45;cursor:default}.canvas-menu { width:196px; max-width:calc(100% - 8px); padding:5px; max-height:calc(100% - 12px); overflow:auto; cursor:default; }.canvas-menu button { display:flex; justify-content:space-between; align-items:center; text-align:left; width:100%; }.canvas-menu .menu-node {justify-content:flex-start;gap:8px;padding:5px 8px}.menu-node span {font-weight:620}.menu-node small {display:block;color:var(--muted);font-weight:400;font-size:.7rem}.menu-head{display:flex;justify-content:space-between;align-items:center;padding:0 8px;font-size:.82rem}.menu-head button{width:auto}.wire-hint{bottom:54px;left:12px;max-width:calc(100% - 24px);padding:3px 8px;font-size:.76rem}
@media(max-width:720px){.flow-viewport{height:420px;min-height:360px}}
</style>
