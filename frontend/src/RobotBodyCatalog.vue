<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ApiError, request, type Session } from './api'
import RobotDraftWorkbench from './RobotDraftWorkbench.vue'
import { robotBodies, robotTypeNames, type ExampleType, type SavedDraft } from './robotBodyDraft'
import { moment } from './dateFormat'
const selected = ref<ExampleType | 'custom'>('biped')
const editing = ref<SavedDraft>()
const versions = ref<SavedDraft[]>([])
const listError = ref('')
const editorNumber = ref(0)
const versionId = ref('')
function newDesign() {
  editing.value = undefined
  versionId.value = ''
  selected.value = 'custom'
  editorNumber.value++
}
function openExample(key: ExampleType) {
  editing.value = undefined
  versionId.value = ''
  selected.value = key
}
function openVersion() {
  const item = versions.value.find(v => v.id === versionId.value)
  if (!item) return
  editing.value = item
  selected.value = 'custom'
  editorNumber.value++
}
function saved(item: SavedDraft) {
  versions.value = [item, ...versions.value.filter(v => v.id !== item.id)]
}
async function loadVersions() {
  listError.value = ''
  try {
    const result = await request<{ items: SavedDraft[] }>('/robotics/body-drafts','GET',undefined,props.session.access_token)
    const ids = new Set(result.items.map(item => item.id))
    versions.value = [...versions.value.filter(item => !ids.has(item.id)), ...result.items]
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('ended','登录已过期，请重新登录。')
    else listError.value = (e as Error).message
  }
}
onMounted(loadVersions)
const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ ended: [message: string]; studio: [] }>()
type Joint = { name: string; min: number; max: number }
const groups = ['全部', '下肢', '上肢', '腰部'] as const
const group = ref<typeof groups[number]>('全部')
const needle = ref('')
const joints = ref<Joint[]>([])
const error = ref('')
const loading = ref(false)
function region(name: string) {
  if (name.includes('_leg_')) return '下肢'
  if (name.includes('_arm_')) return '上肢'
  return '腰部'
}
const filtered = computed(() => joints.value.filter(joint =>
  (group.value === '全部' || region(joint.name) === group.value) && joint.name.includes(needle.value.trim().toLowerCase())))
async function load() {
  loading.value = true
  error.value = ''
  try {
    joints.value = (await request<{ joints: Joint[] }>('/robotics/viewer/model','GET',undefined,props.session.access_token)).joints
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = (e as Error).message
  } finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <section class="rb-card body-choices">
    <div class="rb-row"><div><h2>我的本体</h2><p>从设计图创建本体，或继续编辑已保存的版本。</p></div>
      <button class="rb-primary" @click="newDesign">上传自己的设计图</button>
    </div>
    <label v-if="versions.length" class="catalog-versions">我的本体版本
      <select v-model="versionId" @change="openVersion"><option disabled value="">选择已保存的版本</option>
        <option v-for="v in versions" :key="v.id" :value="v.id">{{ v.name }} · V{{ v.version }} · {{ robotTypeNames[v.robot_type] }} · {{ v.status === 'published' ? '已发布' : '草稿' }} · {{ moment(v.created_at) }}</option>
      </select>
    </label>
    <p v-if="listError" role="alert">{{ listError }} <button @click="loadVersions">重新加载版本</button></p>
  </section>
  <RobotDraftWorkbench v-if="selected === 'custom'" :key="editorNumber" :session="session" :initial-version="editing"
    @saved="saved" @ended="emit('ended',$event)"/>
  <section class="rb-card body-choices"><h2>示例本体</h2>
    <div class="body-options"><button v-for="(item,key) in robotBodies" :key="key" :aria-pressed="selected===key" @click="openExample(key)">
      <strong>{{ item.name }}</strong><small>{{ item.role }}</small></button></div>
  </section>
  <section v-if="selected === 'biped'" class="rb-card rb-body-hero">
    <div><span class="rb-tag">人形机器人</span><h2>Noetix E1</h2><p>浮动基座双足模型，双臂、腰部与双腿共 24 个驱动关节。</p>
      <a href="https://github.com/Noetix-Robotics/noetix_e1_lab/tree/5a1d62d57d26499f10fc840df7b9f9d0331f5c72" target="_blank" rel="noopener noreferrer">查看上游模型 ↗</a></div>
    <div class="rb-model-meta"><dl class="rb-data"><div><dt>模型文件</dt><dd>e1_24dof.xml</dd></div><div><dt>描述格式</dt><dd>MuJoCo MJCF</dd></div></dl>
      <button class="rb-primary" @click="emit('studio')">在工作台查看本体</button></div>
  </section>
  <section v-else-if="selected !== 'custom'" class="rb-card"><span class="rb-tag">建模示例</span><h2>{{ robotBodies[selected].name }}</h2>
    <p>{{ selected === 'wheeled' ? '四个车轮分别连接底盘，以轮轴方向和转角约束为例核对参数。' : '四条腿各包含髋侧摆、髋俯仰与膝关节，用于核对父子层级和关节限位。' }}</p>
  </section>
  <RobotDraftWorkbench v-if="selected !== 'custom'" :key="selected" :session="session" :example="selected"
    @saved="saved" @ended="emit('ended',$event)"/>
  <section v-if="selected === 'biped'" class="rb-card">
    <div class="rb-row"><div><h2>关节参数</h2><p>模型坐标系中的关节限位，单位为弧度。</p></div>
      <input v-model="needle" type="search" aria-label="按关节名称搜索" placeholder="搜索关节名称"></div>
    <div class="rb-filters" aria-label="筛选身体部位"><button v-for="item in groups" :key="item" :aria-pressed="group === item" @click="group = item">{{ item }}</button></div>
    <p v-if="loading" role="status">正在读取模型…</p>
    <p v-else-if="error" role="alert">{{ error }} <button @click="load">重试</button></p>
    <p v-else-if="!filtered.length">未找到匹配的关节。</p>
    <div v-else class="rb-table-wrap"><table><thead><tr><th>关节名称</th><th>部位</th><th>最小角度</th><th>最大角度</th></tr></thead>
      <tbody><tr v-for="joint in filtered" :key="joint.name"><td><code>{{ joint.name }}</code></td><td>{{ region(joint.name) }}</td><td>{{ joint.min }}</td><td>{{ joint.max }}</td></tr></tbody></table></div>
  </section>
</template>
<style scoped>
.catalog-versions {display:grid;gap:5px;max-width:100%;margin-top:12px;font-size:.85rem}
.catalog-versions select {max-width:100%;min-width:0;width:fit-content}
.body-options {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;margin-top:12px}
.body-options button {display:grid;gap:3px;text-align:left;min-width:0}
.body-options small {color:var(--rb-muted);font-weight:400}
@media(max-width:470px){.body-options{grid-template-columns:1fr}.body-options button{display:flex;align-items:center;justify-content:space-between}}
</style>
