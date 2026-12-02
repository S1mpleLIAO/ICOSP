<script setup lang="ts">
import { computed, ref } from 'vue'
import { sceneNames, terrainNames, type SceneKind, type SceneObject, type WorldDraft } from './roboticsTypes'
import { fieldLabel, fieldsFor, makeObject, numericFields, objectError, objectName, objectsIn, sceneGroups } from './robotScene'
import RobotTerrainPlan from './RobotTerrainPlan.vue'

const props = defineProps<{ busy: boolean; source?: WorldDraft; warehouse?: boolean }>()
const emit = defineEmits<{ save: [value: WorldDraft]; close: []; template: [] }>()
const source = props.source
const draft = ref<WorldDraft>({ name: source?.name || '', environment: source?.environment || 'flat',
  position: source ? [...source.position] : [0,0,0], yaw: source?.yaw || 0 })
const objects = ref(objectsIn(source))
const selected = ref(0)
const current = computed(() => objects.value[selected.value])
const problem = ref('')
function append(o: SceneObject) {
  if (objects.value.length >= 32) return
  selected.value = objects.value.length
  objects.value.push(o)
  problem.value = ''
}
function add(kind: SceneKind) {
  const n = objects.value.length
  append(makeObject(kind, { x: 1 + Math.floor(n / 6), y: n % 6 }))
}
function duplicate() {
  const o = current.value
  if (o) append({ ...o, x: o.x > 24.7 ? o.x - .3 : o.x + .3, y: o.y > 24.7 ? o.y - .3 : o.y + .3 })
}
function remove() {
  objects.value.splice(selected.value,1)
  selected.value = Math.max(0, Math.min(selected.value, objects.value.length - 1))
  problem.value = ''
}
function place(x: number, y: number) {
  if (current.value) Object.assign(current.value, { x, y })
}
function setMobility(event: Event) {
  const o = current.value
  if (!o) return
  o.movable = (event.target as HTMLSelectElement).value === 'movable'
  if (!o.movable && (typeof o.mass !== 'number' || o.mass < .05 || o.mass > 100)) o.mass = 2
}
function submit() {
  problem.value = ''
  const config = draft.value
  if (config.environment === 'custom') {
    for (const [index, o] of objects.value.entries()) {
      const issue = objectError(o)
      if (issue) {
        selected.value = index
        problem.value = '物体 '+(index+1)+' · '+objectName(o)+'：'+issue
        return
      }
    }
  }
  if (config.name.trim()) emit('save', { ...config, name: config.name.trim(),
    ...(config.environment === 'custom' && { objects: objects.value.map(o => ({...o})) }) })
}
</script>
<template>
  <form class="rb-card rb-form world-editor" @submit.prevent="submit">
    <div class="rb-row"><h2>{{ warehouse ? '从仓库通行测试场创建' : source ? '复制世界实例' : '创建世界实例' }}</h2>
      <button v-if="!source && !draft.name && !objects.length" type="button" @click="emit('template')">使用仓库通行测试场</button>
    </div>
    <label>实例名称<input v-model="draft.name" required maxlength="80" placeholder="例如，底盘转向测试场" pattern=".*\S.*"></label>
    <label>地形<select v-model="draft.environment"><option v-for="(label, key) in terrainNames" :key="key" :value="key">{{ label }}</option></select></label>
    <template v-if="draft.environment === 'custom'">
      <p v-if="warehouse" class="route-note">从起点沿 +X 穿过门洞，将箱体推入目标区。门后左侧的坡道可测试爬坡。</p>
      <RobotTerrainPlan :objects="objects" :position="draft.position" :yaw="draft.yaw" :selected="selected" editable @select="selected=$event" @move="place"/>
      <section class="palette"><div class="rb-row"><h3>添加场景物体</h3><small>{{ objects.length }} / 32</small></div>
        <div v-for="group in sceneGroups" :key="group.name" class="palette-group"><span>{{ group.name }}</span>
          <div class="rb-buttons"><button v-for="kind in group.kinds" :key="kind" type="button" :disabled="objects.length>=32" :aria-label="'添加'+sceneNames[kind]" @click="add(kind)">{{ sceneNames[kind] }}</button></div>
        </div>
      </section>
      <fieldset v-if="current" class="object-panel"><legend>物体设置</legend>
        <label>选中物体<select v-model.number="selected" aria-label="选中物体"><option v-for="(o,i) in objects" :key="i" :value="i">{{ i+1 }} · {{ objectName(o) }}</option></select></label>
        <label v-if="current.kind==='box'">箱体状态<select aria-label="箱体状态" :value="current.movable ? 'movable' : 'fixed'" @change="setMobility"><option value="fixed">固定</option><option value="movable">可推动</option></select></label>
        <div class="rb-coordinates"><label v-for="key in fieldsFor(current)" :key="key">{{ fieldLabel(current,key) }}
          <input v-model.number="current[key]" type="number" :step="key==='steps' ? 1 : 'any'" required :min="numericFields[key].min" :max="numericFields[key].max">
        </label></div>
        <small v-if="current.kind==='ramp' || current.kind==='stairs'">旋转角为 0° 时，沿 +X 方向上升。</small>
        <small v-if="current.kind==='gate'">净宽为两柱内缘间距，净高为地面到横梁底部的距离。</small>
        <small v-if="current.kind==='goal'">目标区是地面标记，机器人和道具均可穿过。</small>
        <div class="rb-buttons"><button type="button" :disabled="objects.length>=32" @click="duplicate">复制物体</button><button type="button" @click="remove">删除物体</button></div>
      </fieldset>
      <p v-if="problem" class="rb-notice error" role="alert">{{ problem }}</p>
    </template>
    <fieldset><legend>初始位置偏移（米）</legend><div class="rb-coordinates">
      <label v-for="(axis,i) in ['X','Y','Z']" :key="axis">{{ axis }}<input v-model.number="draft.position[i]" required type="number" min="-1000" max="1000" step="any"></label>
    </div></fieldset>
    <label>初始航向角（度）<input v-model.number="draft.yaw" required type="number" min="-3600" max="3600" step="any"></label>
    <div class="rb-buttons"><button type="submit" class="rb-primary" :disabled="busy">{{ busy ? '正在保存…' : '保存实例' }}</button><button type="button" :disabled="busy" @click="emit('close')">取消</button></div>
  </form>
</template>
<style scoped>
.palette,.object-panel { display:grid; gap:10px; }
.palette-group { display:grid; grid-template-columns:minmax(6rem,auto) 1fr; align-items:baseline; gap:6px 12px; }
.palette-group > span,small { font-size:.8rem; color:var(--rb-muted); }
.palette-group .rb-buttons { gap:6px; }
.rb-form .object-panel { padding:14px; border:1px solid var(--rb-border); border-radius:8px; }
.object-panel legend { padding-inline:4px; font-weight:650; color:var(--rb-ink); }
.rb-card .route-note { margin:0; padding:8px 12px; border-left:3px solid #6c9eb8; background:var(--rb-wash); }
@media (max-width:500px) { .palette-group { grid-template-columns:1fr; } .object-panel .rb-coordinates { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
