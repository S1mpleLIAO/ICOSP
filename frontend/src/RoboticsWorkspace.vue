<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { ApiError, request, sessionDraftPrefix, type Session } from './api'
import { moment } from './dateFormat'
import { roboticsHome, roboticsSections } from './navigation'
import RobotAssetInfo from './RobotAssetInfo.vue'
import RobotBodyCatalog from './RobotBodyCatalog.vue'
import RobotExamples from './RobotExamples.vue'
import RobotTerrainPlan from './RobotTerrainPlan.vue'
import RobotWorldForm from './RobotWorldForm.vue'
import { objectName, objectSummary, objectsIn, warehouseDraft } from './robotScene'
import { modeNames, terrainNames, type Asset, type RoboticsPage, type Run, type RunMode, type Workspace, type World, type WorldDraft } from './roboticsTypes'

const WheelSimulation = defineAsyncComponent(() => import('./WheelSimulation.vue'))
const wheelBody = ref(new URLSearchParams(location.search).get('body') || '')
function selectBody(id: string) {
  wheelBody.value = id
  history.replaceState(history.state, '', location.pathname + (id ? '?body=' + encodeURIComponent(id) : ''))
}
const RobotViewer = defineAsyncComponent(() => import('./RobotViewer.vue'))
const props = defineProps<{ session: Session; page: RoboticsPage }>()
const emit = defineEmits<{ navigate: [path: string]; ended: [message: string] }>()
const descriptions: Record<RoboticsPage, string> = {
  studio: '选择本体和世界，验证底盘运动或回放 E1 动作。',
  bodies: '查看本体模型、驱动关节及其运动范围。',
  worlds: '布置场地结构、地形与交互物体，设置机器人起点和朝向。',
  assets: '检查参考动作和控制策略，并将资产载入仿真工作台。',
  training: '查看训练方案的观测输入、奖励设计和验证方法。',
  planning: '查看任务分解、行动顺序和完成条件。',
}
const data = ref<Workspace>({ bodies: [], assets: [], worlds: [], runs: [] })
const loading = ref(true)
const loaded = ref(false)
const working = ref('')
const error = ref('')
const message = ref('')
const creating = ref(false)
const worldSource = ref<WorldDraft>()
const fromWarehouse = ref(false)
function createWorld(source?: World, warehouse = false) {
  fromWarehouse.value = warehouse
  worldSource.value = warehouse ? warehouseDraft() : source ? { ...source, name: source.name.slice(0, 75) + ' 副本' } : undefined
  creating.value = true
}
const uploadInput = ref<HTMLInputElement>()
const filter = ref<'all' | Asset['kind']>('all')
const assetFocus = ref('')
const runFocus = ref('')
const replay = ref(0)
const activeSavedRun = ref<Run>()
const viewer = ref<{ recording: () => { session_id: string; frame: number } | null }>()
const recording = computed(() => viewer.value?.recording?.() ?? null)
const storageKey = sessionDraftPrefix + 'robotics.' + props.session.user_id
const choice = ref({ world: 'flat', motion: 'dance1', policy: '', mode: 'reference' as RunMode })
try {
  const saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
  if (saved && typeof saved.world === 'string' && typeof saved.motion === 'string' && typeof saved.policy === 'string' && saved.mode in modeNames) choice.value = saved
} catch { /* Storage may be unavailable. */ }
function remember() {
  try { sessionStorage.setItem(storageKey,JSON.stringify(choice.value)) } catch { /* In-memory choices remain usable. */ }
}
watch(choice,() => {
  if (activeSavedRun.value) message.value = ''
  activeSavedRun.value = undefined
  remember()
},{deep:true,flush:'sync'})
watch(() => props.page, page => {
  error.value = ''; message.value = ''; creating.value = false
  if (page === 'studio') wheelBody.value = new URLSearchParams(location.search).get('body') || ''
  if (['studio','worlds','assets'].includes(page)) void load()
})
const motions = computed(() => data.value.assets.filter(a => a.kind === 'motion'))
const policies = computed(() => data.value.assets.filter(a => a.kind === 'policy' && a.details.compatible))
const activePolicy = computed(() => policies.value.find(p => p.id === choice.value.policy))
const world = computed(() => data.value.worlds.find(w => w.id === choice.value.world))
const worldObjects = computed(() => objectsIn(world.value))
const motion = computed(() => motions.value.find(a => a.id === choice.value.motion))
const displayWorld = computed(() => activeSavedRun.value?.world || world.value)
const displayMotionId = computed(() => activeSavedRun.value?.asset_id || motion.value?.id)
const visibleAssets = computed(() => data.value.assets.filter(a => filter.value === 'all' || a.kind === filter.value))
const asset = computed(() => visibleAssets.value.find(a => a.id === assetFocus.value) || visibleAssets.value[0])
const run = computed(() => data.value.runs.find(r => r.id === runFocus.value))
const builtin = computed(() => data.value.assets.find(a => a.id === 'dance1'))
function go(page: RoboticsPage) {
  remember()
  emit('navigate',roboticsHome + (page === 'studio' ? '' : '/' + page))
}
function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('ended','登录已过期，请重新登录。')
  else error.value = e instanceof Error ? e.message : '操作未完成，请重试。'
}
async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await request<Workspace>('/robotics/workspace','GET',undefined,props.session.access_token)
    if (!world.value) choice.value.world = data.value.worlds[0]?.id || ''
    if (!motion.value) choice.value.motion = motions.value[0]?.id || ''
    if (!policies.value.some(a => a.id === choice.value.policy)) choice.value.policy = ''
    loaded.value = true
  } catch (e) { fail(e) }
  finally { loading.value = false }
}
async function act(name: string, fn: () => Promise<void>) {
  if (working.value) return
  working.value = name
  error.value = ''
  message.value = ''
  try { await fn() } catch (e) { fail(e) }
  finally { working.value = '' }
}
function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  void act('upload', async () => {
    const form = new FormData()
    form.append('file',file)
    const item = await request<Asset>('/robotics/assets','POST',form,props.session.access_token)
    data.value.assets = [item,...data.value.assets.filter(a => a.id !== item.id)]
    filter.value = 'all'
    assetFocus.value = item.id
    if (props.page === 'studio') {
      if (item.kind === 'motion') choice.value.motion = item.id
      else if (item.details.compatible) {
        choice.value.mode = 'physics'
        choice.value.policy = item.id
      }
    }
    message.value = '已导入 ' + item.name + (item.kind === 'policy' && !item.details.compatible ? '。' + (item.details.compatibility || '可在资产目录查看兼容性。') : '')
  })
}
function download(item: Asset) {
  void act('download',async () => {
    const response = await fetch('/api/v1/robotics/assets/' + encodeURIComponent(item.id) + '/file',{
      headers:{Authorization:'Bearer ' + props.session.access_token}, credentials:'omit',redirect:'error',signal:AbortSignal.timeout(120000),
    })
    if (!response.ok) throw new ApiError(response.status,'下载失败，请重试。')
    const url = URL.createObjectURL(await response.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = item.name.toLowerCase().endsWith('.' + item.format) ? item.name : item.name + '.' + item.format
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url),60000)
  })
}
function useAsset(item: Asset) {
  if (item.kind === 'motion') choice.value.motion = item.id
  else if (item.details.compatible) {
    choice.value.mode = 'physics'
    choice.value.policy = item.id
  } else return
  go('studio')
}
function saveWorld(draft: WorldDraft) {
  void act('world',async () => {
    const item = await request<World>('/robotics/worlds','POST',draft,props.session.access_token)
    data.value.worlds.unshift(item)
    choice.value.world = item.id
    creating.value = false
    message.value = '已保存世界实例「' + item.name + '」。'
  })
}
function saveRun() {
  const state = recording.value
  if (!motion.value || !world.value || !state || activeSavedRun.value) return
  void act('run',async () => {
    const config = { world_id: choice.value.world, asset_id: choice.value.motion, mode: choice.value.mode,
      policy_id: choice.value.mode === 'physics' ? choice.value.policy || null : null,
      session_id: state.session_id, frame: state.frame }
    const item = await request<Run>('/robotics/runs','POST',config,props.session.access_token)
    data.value.runs.unshift(item)
    runFocus.value = item.id
    message.value = '已保存从第 1 帧到第 ' + item.recorded_frames + ' 帧的实验轨迹。'
  })
}
function restoreRun(item: Run, savedTrajectory: boolean) {
  if (!savedTrajectory && (!data.value.worlds.some(w => w.id === item.world.id) || !motions.value.some(a => a.id === item.asset_id)
      || (item.policy_id && !policies.value.some(a => a.id === item.policy_id)))) {
    error.value = '实验引用的世界、动作或策略不可用。'
    return
  }
  error.value = ''
  choice.value = { world: item.world.id, motion: item.asset_id, mode: item.mode, policy: item.policy_id || '' }
  activeSavedRun.value = savedTrajectory ? item : undefined
  replay.value++
  message.value = savedTrajectory ? '已载入保存的轨迹。' : '已按保存的配置重新载入完整实验。'
  document.querySelector('.rb-title')?.scrollIntoView({block:'start'})
}
onMounted(() => {
  if (['studio','worlds','assets'].includes(props.page)) void load()
})
</script>
<template>
  <article class="rb-workspace">
    <header class="rb-title"><div><h1>{{ roboticsSections[page] }}</h1><p>{{ descriptions[page] }}</p></div>
      <button v-if="page === 'assets'" class="rb-primary" :disabled="!!working || !loaded" @click="uploadInput?.click()">{{ working === 'upload' ? '正在导入…' : '导入资产' }}</button>
      <div v-if="page === 'worlds' && !creating" class="rb-buttons">
        <button :disabled="creating || !loaded" @click="createWorld(undefined,true)">仓库通行测试场</button>
        <button class="rb-primary" :disabled="creating || !loaded" @click="createWorld()">创建世界实例</button></div>
    </header>
    <input v-if="page === 'assets' || page === 'studio'" ref="uploadInput" type="file" accept=".csv,.npz,.onnx" hidden @change="upload">
    <p v-if="error" role="alert" class="rb-notice error">{{ error }} <button v-if="!loaded" @click="load">重试</button></p>
    <p v-if="message" role="status" class="rb-notice">{{ message }}</p>
    <RobotBodyCatalog v-if="page === 'bodies'" :session="session" @studio="go('studio')" @ended="emit('ended',$event)"/>
    <RobotExamples v-else-if="page === 'training' || page === 'planning'" :page="page" @navigate="go"/>
    <p v-else-if="loading" role="status" class="rb-card">正在读取机器人工作区…</p>
    <template v-else-if="loaded && page === 'studio'">
      <div class="rb-studio">
        <div class="rb-viewport">
          <WheelSimulation v-if="wheelBody && world && data.bodies.some(b => b.id === wheelBody)" :key="wheelBody + world.id" :session="session" :body-id="wheelBody" :world="world" @ended="emit('ended',$event)"/>
          <p v-else-if="wheelBody" class="rb-card" role="status">此本体版本不可用，请重新选择机器人本体。</p>
          <RobotViewer v-else-if="displayWorld && displayMotionId" ref="viewer" :key="replay" :recorded-run="activeSavedRun?.id" @ended="emit('ended',$event)" :session="session" :world="displayWorld" :motion-id="displayMotionId" :playback="choice.mode === 'physics' ? 'tracking' : 'kinematic'" :policy-id="choice.mode === 'physics' && choice.policy ? choice.policy : undefined"/>
          <p v-else class="rb-card">请选择世界和动作以开启视窗。</p>
        </div>
        <aside class="rb-card rb-form rb-config"><h2>实验配置</h2>
          <label>机器人本体<select :value="wheelBody" @change="selectBody(($event.target as HTMLSelectElement).value)">
            <option value="">Noetix E1 · 24 DOF</option>
            <option v-for="b in data.bodies" :key="b.id" :value="b.id">{{ b.name }} · V{{ b.version }}</option>
          </select></label>
          <label>世界实例<select v-model="choice.world"><option v-for="w in data.worlds" :key="w.id" :value="w.id">{{ w.name }}</option></select></label>
          <template v-if="!wheelBody">
          <label>参考动作<select v-model="choice.motion"><option v-for="a in motions" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label>执行方式<select v-model="choice.mode"><option v-for="(name,key) in modeNames" :key="key" :value="key">{{ name }}</option></select></label>
          <label v-if="choice.mode === 'physics'">控制器<select v-model="choice.policy"><option value="">关节 PD 跟踪</option><option v-for="a in policies" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <p v-if="choice.mode === 'physics' && activePolicy" class="rb-policy-note">{{ activePolicy.details.compatibility }}<template v-if="activePolicy.details.profile === 'walk'">。参考动作提供起点与时间轴，行走方向由速度指令控制。</template></p>
          <div v-if="motion" class="rb-meta-line"><span>{{ motion.details.frames }} 帧</span><span>{{ motion.details.fps }} Hz</span><span>{{ motion.format.toUpperCase() }}</span></div>
          <template v-if="activeSavedRun"><p class="rb-note">已保存轨迹 · 第 1 至 {{ activeSavedRun.recorded_frames }} 帧</p>
            <button class="rb-primary" @click="restoreRun(activeSavedRun,false)">退出回放并重新运行</button>
          </template>
          <template v-else><p v-if="recording" class="rb-range">可保存第 1 至 {{ recording.frame + 1 }} 帧</p>
            <button class="rb-primary" :disabled="!!working || !recording" @click="saveRun">{{ working === 'run' ? '正在保存…' : '保存实验轨迹' }}</button>
          </template>
          <div class="rb-links"><button :disabled="!!working" @click="uploadInput?.click()">{{ working === 'upload' ? '正在导入…' : '导入动作或策略' }}</button><button @click="go('assets')">管理动作与策略</button><button v-if="builtin" :disabled="!!working" @click="download(builtin)">下载舞蹈样例</button></div>
          </template>
        </aside>
      </div>
      <section v-if="!wheelBody" class="rb-card"><div class="rb-row"><div><h2>实验记录</h2><p>回放已保存的轨迹，或使用相同的世界、动作和控制器重新运行。</p></div><span class="rb-count">{{ data.runs.length }} 条记录</span></div>
        <p v-if="!data.runs.length" class="rb-empty">尚无实验记录。在视窗中播放动作并保存轨迹后，可在此复查。</p>
        <div v-else class="rb-table-wrap"><table><thead><tr><th>参考动作</th><th>世界</th><th>方式</th><th>保存时间</th><th>操作</th></tr></thead>
          <tbody><tr v-for="r in data.runs" :key="r.id"><td>{{ r.asset_name }}</td><td>{{ r.world.name }}</td><td>{{ modeNames[r.mode] }}</td><td>{{ moment(r.created_at) }}</td><td><button :aria-expanded="runFocus === r.id" @click="runFocus = runFocus === r.id ? '' : r.id">{{ runFocus === r.id ? '收起' : '查看' }}</button></td></tr></tbody>
        </table></div>
        <div v-if="run" class="rb-run-detail"><div class="rb-row"><h3>实验详情</h3><div class="rb-buttons"><button v-if="run.recorded_frames" class="rb-primary" @click="restoreRun(run,true)">回放已保存轨迹</button><button @click="restoreRun(run,false)">按配置重新运行</button></div></div>
          <dl class="rb-data"><div><dt>保存帧范围</dt><dd>{{ run.recorded_frames ? '第 1 至 ' + run.recorded_frames + ' 帧' : '仅保存配置' }}</dd></div><div><dt>实验编号</dt><dd><code>{{ run.id }}</code></dd></div><div><dt>初始位置 / 航向</dt><dd>{{ run.world.position.join(', ') }} m / {{ run.world.yaw }}°</dd></div>
            <div><dt>控制方式</dt><dd>{{ run.mode === 'reference' ? modeNames.reference : (data.assets.find(a => a.id === run?.policy_id)?.name || '关节 PD 跟踪') }}</dd></div></dl>
        </div>
      </section>
    </template>
    <div v-else-if="loaded && page === 'worlds'" class="rb-split">
      <section class="rb-card"><h2>世界目录</h2><div class="rb-list"><button v-for="w in data.worlds" :key="w.id" class="rb-list-item" :aria-pressed="world?.id === w.id && !creating" @click="choice.world=w.id; creating=false">
        <strong>{{ w.name }}</strong><small>{{ terrainNames[w.environment] }}</small></button></div><p v-if="!data.worlds.length">尚无世界实例。</p></section>
      <RobotWorldForm v-if="creating" :key="fromWarehouse ? 'warehouse' : 'world'" :source="worldSource" @template="createWorld(undefined,true)" :warehouse="fromWarehouse" :busy="working === 'world'" @save="saveWorld" @close="creating=false"/>
      <section v-else-if="world" class="rb-card"><span class="rb-tag">世界实例</span><h2>{{ world.name }}</h2><dl class="rb-data">
        <div><dt>地形</dt><dd>{{ terrainNames[world.environment] }}</dd></div>
        <div><dt>位置偏移 (X, Y, Z)</dt><dd>{{ world.position.join(', ') }} m</dd></div><div><dt>初始航向</dt><dd>{{ world.yaw }}°</dd></div>
      </dl>
      <template v-if="world.environment === 'custom'">
        <RobotTerrainPlan :objects="worldObjects" :position="world.position" :yaw="world.yaw"/>
        <details v-if="worldObjects.length" class="rb-formats"><summary>场景物体参数（{{ worldObjects.length }}）</summary>
          <ol><li v-for="(o,i) in worldObjects" :key="i"><strong>{{ objectName(o) }}</strong> · {{ objectSummary(o) }}</li></ol>
        </details>
      </template>
      <div class="rb-buttons"><button class="rb-primary" @click="go('studio')">在此世界中仿真</button><button @click="createWorld(world)">复制为新实例</button></div></section>
    </div>
    <div v-else-if="loaded && page === 'assets'" class="rb-split">
      <section class="rb-card"><h2>资产目录</h2><p>支持 E1 参考动作（CSV、NPZ）和 ONNX 控制策略。</p>
        <details class="rb-formats"><summary>动作文件格式说明</summary><p>CSV 无表头，每帧 31 列。前 3 列为平移（米），随后为根节点四元数（x、y、z、w）和 MJCF 顺序的 24 个关节角（弧度），采样率 30 Hz。</p><p>NPZ 使用 E1 IsaacLab 的 fps、joint_pos、body_pos_w 和 body_quat_w 数组。</p></details>
        <div class="rb-filters" aria-label="筛选资产类型"><button v-for="(name,key) in {all:'全部',motion:'动作',policy:'策略'}" :key="key" :aria-pressed="filter === key" @click="filter=key">{{ name }}</button></div>
        <div class="rb-list"><button v-for="a in visibleAssets" :key="a.id" class="rb-list-item" :aria-pressed="asset?.id === a.id" @click="assetFocus=a.id">
          <strong>{{ a.name }}</strong><small>{{ a.kind === 'motion' ? '参考动作' : '控制策略' }} · {{ a.format.toUpperCase() }}</small></button></div><p v-if="!visibleAssets.length">此分类中尚无资产。</p></section>
      <section v-if="asset" class="rb-card"><span class="rb-tag">{{ asset.kind === 'motion' ? '参考动作' : '控制策略' }}</span><h2>{{ asset.name }}</h2>
        <RobotAssetInfo :asset="asset"/><div class="rb-buttons"><button class="rb-primary" :disabled="asset.kind === 'policy' && !asset.details.compatible" @click="useAsset(asset)">载入工作台</button><button :disabled="!!working" @click="download(asset)">{{ working === 'download' ? '正在下载…' : '下载原文件' }}</button></div>
      </section>
    </div>
  </article>
</template>
<style src="./robotics-workspace.css"></style>
