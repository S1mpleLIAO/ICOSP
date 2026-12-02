<script setup lang="ts">
import { computed, useId } from 'vue'
import { footprint, objectName } from './robotScene'
import type { SceneObject } from './roboticsTypes'

const props = defineProps<{ objects: SceneObject[]; position: number[]; yaw: number; selected?: number; editable?: boolean }>()
const emit = defineEmits<{ move: [x: number, y: number]; select: [index: number] }>()
const gridId = 'terrain-grid-' + useId().replace(/[^\w-]/g, '')
const extent = computed(() => {
  let limit = Math.max(3, Math.abs(props.position[0]) + .5, Math.abs(props.position[1]) + .5)
  for (const o of props.objects) {
    const [l, w] = footprint(o)
    const rad = o.yaw * Math.PI / 180
    const c = Math.abs(Math.cos(rad)), s = Math.abs(Math.sin(rad))
    limit = Math.max(limit, Math.abs(o.x) + (l*c + w*s)/2 + .4, Math.abs(o.y) + (w*c + l*s)/2 + .4)
  }
  return Math.ceil(limit)
})
const scale = computed(() => 180 / extent.value)
const shapes = computed(() => props.objects.map((o,i) => {
  const [l, w] = footprint(o)
  return { o, i, l: l * scale.value, w: w * scale.value }
}).sort((a,b) => Number(b.o.kind === 'goal') - Number(a.o.kind === 'goal')))
function transform(x: number, y: number, yaw: number) {
  return 'translate(' + (180+x*scale.value) + ' ' + (180-y*scale.value) + ') rotate(' + -yaw + ')'
}
function move(event: MouseEvent) {
  if (!props.editable || !props.objects.length) return
  const svg = event.currentTarget as SVGSVGElement
  const matrix = svg.getScreenCTM()
  if (!matrix) return
  const p = new DOMPoint(event.clientX,event.clientY).matrixTransform(matrix.inverse())
  const meters = (v: number) => Math.max(-25, Math.min(25, Math.round(v / scale.value * 100) / 100))
  emit('move', meters(p.x-180), meters(180-p.y))
}
</script>
<template>
  <figure class="terrain-plan">
    <figcaption><strong>场地俯视图</strong><small>每格 {{ +(extent / 3).toFixed(2) }} 米 · 上方 +Y，右侧 +X</small></figcaption>
    <svg class="terrain-map" :class="{ editable: editable && objects.length }" viewBox="0 0 360 360" role="img" aria-label="场地俯视图，箭头表示机器人起点与朝向" @click="move">
      <defs><pattern :id="gridId" width="60" height="60" patternUnits="userSpaceOnUse"><path d="M 0 60 V 0 H 60" fill="none" stroke="#cad8e3" stroke-width="1"/></pattern></defs>
      <rect width="360" height="360" :fill="'url(#'+gridId+')'"/>
      <path d="M 180 0 V 360 M 0 180 H 360" stroke="#adc1d0" stroke-dasharray="3 3"/>
      <g v-for="{o,i,l,w} in shapes" :key="i" :transform="transform(o.x,o.y,o.yaw)" :class="['object',o.kind,{movable:o.movable}]" @click.stop="editable && emit('select',i)">
        <title>{{ i+1 }} · {{ objectName(o) }}</title>
        <circle v-if="o.kind==='ball' || o.kind==='post'" :r="l/2"/>
        <template v-else-if="o.kind==='gate'">
          <rect :x="-l/2" :y="-w/2" :width="Math.max(0,(l-(o.opening || 0)*scale)/2)" :height="w"/>
          <rect :x="(o.opening || 0)*scale/2" :y="-w/2" :width="Math.max(0,(l-(o.opening || 0)*scale)/2)" :height="w"/>
          <path :d="'M '+(-(o.opening || 0)*scale/2)+' 0 h '+(o.opening || 0)*scale" stroke-dasharray="2 3" opacity=".7"/>
        </template>
        <rect v-else :x="-l/2" :y="-w/2" :width="l" :height="w"/>
        <g v-if="o.kind==='stairs' && Number.isInteger(o.steps) && o.steps!>=2 && o.steps!<=12">
          <line v-for="n in o.steps!-1" :key="n" :x1="-l/2+l*n/o.steps!" :x2="-l/2+l*n/o.steps!" :y1="-w/2" :y2="w/2"/>
        </g>
        <path v-if="o.kind==='ramp' || o.kind==='stairs'" :d="'M '+(-l*.25)+' 0 H '+(l*.25)+' m '+(-l*.13)+' '+(-w*.2)+' L '+(l*.25)+' 0 l '+(-l*.13)+' '+(w*.2)" class="direction"/>
        <rect v-if="editable && selected===i" :x="-l/2-3" :y="-w/2-3" :width="l+6" :height="w+6" class="selection"/>
      </g>
      <g :transform="transform(position[0],position[1],yaw)" class="origin"><title>机器人起点</title><path d="M 9 0 -6 -5 -4 0 -6 5 Z"/></g>
    </svg>
    <div class="legend"><span><i class="swatch origin-key"/>机器人起点</span><span v-if="objects.some(o=>o.kind==='goal')"><i class="swatch goal-key"/>目标区</span>
      <span v-if="objects.some(o=>o.movable || o.kind==='ball')"><i class="swatch movable-key"/>可动物体</span></div>
    <small v-if="editable && objects.length">点击物体选中，点击空白处移动。也可直接输入坐标。</small>
  </figure>
</template>
<style scoped>
.terrain-plan { margin:0; display:grid; gap:8px; }
figcaption,.legend { display:flex; flex-wrap:wrap; align-items:center; gap:6px 14px; }
figcaption { justify-content:space-between; }
small,.legend { font-size:.78rem; color:var(--rb-muted); }
.terrain-map { width:min(100%,26rem); aspect-ratio:1; justify-self:center; display:block; overflow:hidden; border:1px solid var(--rb-border); border-radius:8px; background:#f5f9fc; }
.editable { cursor:crosshair; }
.editable .object { cursor:pointer; }
.object { fill:#9baebd; stroke:#465e70; stroke-width:1; }
.box,.step { fill:#c2b49d; stroke:#756449; }
.ramp,.stairs { fill:#c6dbeb; stroke:#567e9b; }
.ball,.movable { fill:#f4c47e; stroke:#895815; }
.goal { fill:#d6ece2; fill-opacity:.72; stroke:#388268; stroke-dasharray:4 3; }
.selection { stroke:#115b9e; stroke-width:2; stroke-dasharray:4 2; fill:none; pointer-events:none; }
.direction { fill:none; stroke:#315d80; stroke-width:1.7; }
.origin { pointer-events:none; fill:#137351; stroke:white; stroke-width:1.2; }
.legend span { display:inline-flex; align-items:center; gap:6px; }
.swatch { width:12px; height:10px; display:inline-block; }
.origin-key { background:#137351; clip-path:polygon(0 0,100% 50%,0 100%,20% 50%); }
.goal-key { background:#d6ece2; border:1px dashed #388268; }
.movable-key { background:#f4c47e; border:1px solid #895815; }
</style>
