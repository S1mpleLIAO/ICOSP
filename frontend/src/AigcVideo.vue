<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ApiError, request, type Session } from './api'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ ended: [message: string] }>()
const models: Record<string,string> = { 'video-fast':'H3 极速版', 'video-cinema-a':'H3 影视 A', 'video-cinema-b':'H3 影视 B', 'seedance2.0':'Seedance 2.0', 'seedance2.5':'Seedance 2.5' }
const states: Record<string,string> = {pending:'等待提交',queued:'排队中',in_progress:'生成中',completed:'已完成',failed:'失败'}
type Job = {id:string; params:{model:string; prompt:string; duration:number}; status:string; message:string; created_at:string}
const model = ref('video-fast'), prompt = ref(''), duration = ref(5), size = ref('1344x768'), ratio = ref('16:9'), seed = ref<number | string>(2026)
const soundscape = ref('')
const music = ref('')
const seedMode = ref<'fixed' | 'random'>('fixed')
const promptLength = computed(() => {
  const parts = [prompt.value.trim()]
  if (soundscape.value.trim()) parts.push('声音描述：' + soundscape.value.trim())
  if (music.value.trim()) parts.push('配乐描述：' + music.value.trim())
  return Array.from(parts.join('\n')).length
})
const seedance = computed(() => model.value.startsWith('seedance'))
const tasks = ref<Job[]>([]), selected = ref(''), busy = ref(false), mediaBusy = ref(false)
const job = computed(() => tasks.value.find(x => x.id === selected.value))
const playbackError = ref(false)
const formError = ref(''), historyError = ref(''), mediaError = ref(''), video = ref('')
let timer: ReturnType<typeof setTimeout>, alive = true, requestVersion = 0, mediaAbort: AbortController | undefined
let pending: {body:string; key:string} | undefined
const storageKey = 'icosp.draft.v1.video.' + props.session.user_id
try { pending = JSON.parse(sessionStorage.getItem(storageKey) || 'null') } catch { /* storage unavailable */ }
watch(model, () => { duration.value = Math.min(Math.max(Number(duration.value)||5, seedance.value?4:1), 15) })
function errorMessage(e: unknown) {
  if (e instanceof ApiError && e.status===401) emit('ended','登录已过期，请重新登录。')
  return e instanceof Error ? e.message : '请求失败，请重试'
}
async function refresh() {
  const version = ++requestVersion
  clearTimeout(timer)
  try {
    const data = await request<{items:Job[]}>('/aigc/videos','GET',undefined,props.session.access_token)
    if (!alive || version !== requestVersion) return
    tasks.value = data.items
    if (!job.value) selected.value = data.items[0]?.id || ''
    historyError.value = ''
  } catch(e) { if (alive && version===requestVersion) historyError.value = errorMessage(e) }
  finally { if (alive && version===requestVersion && (historyError.value || tasks.value.some(x=>!['completed','failed'].includes(x.status)))) timer = setTimeout(refresh,5000) }
}
function newKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('')
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-')
}
async function submit() {
  if (busy.value || !prompt.value.trim() || promptLength.value > 5000) return
  const [width,height] = size.value.split('x').map(Number)
  const params = {model:model.value, prompt:prompt.value.trim(), duration:duration.value,
    ...(seedance.value ? {aspect_ratio:ratio.value} : {width,height}),
    ...(soundscape.value.trim() ? {soundscape:soundscape.value.trim()} : {}),
    ...(music.value.trim() ? {music:music.value.trim()} : {}),
    ...(model.value!=='seedance2.0' && seedMode.value==='fixed' && seed.value!=='' ? {seed:Number(seed.value)} : {})}
  const body = JSON.stringify(params)
  if (pending?.body !== body) pending = {body,key:newKey()}
  try { sessionStorage.setItem(storageKey, JSON.stringify(pending)) } catch { /* in-memory key retained */ }
  busy.value = true; formError.value = ''
  try {
    const task = await request<Job>('/aigc/videos','POST',params,props.session.access_token,{'Idempotency-Key':pending!.key})
    pending = undefined
    try { sessionStorage.removeItem(storageKey) } catch { /* optional storage */ }
    if (!alive) return
    tasks.value = [task,...tasks.value.filter(x=>x.id!==task.id)]
    selected.value = task.id
    await refresh()
  } catch(e) { if (alive) formError.value = errorMessage(e) }
  finally { busy.value = false }
}
function clearMedia() {
  playbackError.value = false
  mediaAbort?.abort()
  if (video.value) URL.revokeObjectURL(video.value)
  video.value = ''; mediaError.value = ''; mediaBusy.value = false
}
async function loadMedia() {
  clearMedia()
  if (job.value?.status !== 'completed') return
  const abort = new AbortController(); mediaAbort = abort; mediaBusy.value = true
  try {
    const res = await fetch('/api/v1/aigc/videos/'+job.value.id+'/media',{headers:{Authorization:'Bearer '+props.session.access_token},signal:abort.signal})
    if (!res.ok) throw new ApiError(res.status,'成片读取失败，请重试')
    const blob = await res.blob()
    if (!abort.signal.aborted) video.value = URL.createObjectURL(blob)
  } catch(e) { if (!abort.signal.aborted) mediaError.value = errorMessage(e) }
  finally { if (!abort.signal.aborted) mediaBusy.value = false }
}
watch([selected,()=>job.value?.status], loadMedia)
onMounted(refresh)
onBeforeUnmount(()=>{alive=false; clearTimeout(timer); clearMedia()})
</script>
<template>
<article class="video-studio">
  <h1>文生视频</h1>
  <div class="studio-columns">
    <form class="studio-panel" @submit.prevent="submit">
      <h2>创作参数</h2>
      <label>影作模型<select v-model="model"><option v-for="(name,key) in models" :key="key" :value="key">{{ name }}</option></select></label>
      <label>画面描述<textarea v-model="prompt" rows="5" required maxlength="5000" placeholder="描述主体、动作和镜头运动"/></label>
      <label>声音描述（可选）<textarea v-model="soundscape" rows="2" maxlength="2000" placeholder="例如：雨打窗沿，远处有雷声"/></label>
      <label>配乐描述（可选）<input v-model="music" maxlength="1000" placeholder="例如：舒缓的钢琴独奏，音量较低"></label>
      <small :role="promptLength > 5000 ? 'alert' : undefined">合成提示词 {{ promptLength }} / 5000 字</small>
      <div class="studio-pair">
        <label v-if="seedance">画幅 · 480p<select v-model="ratio"><option v-for="r in ['16:9','9:16','1:1','4:3','3:4','21:9']" :key="r">{{ r }}</option></select></label>
        <label v-else>输出尺寸<select v-model="size"><option v-for="s in ['1344x768','768x1344','768x768','864x480','480x864','480x480']" :key="s" :value="s">{{ s.replace('x',' × ') }}</option></select></label>
        <label>时长（秒）<input v-model.number="duration" type="number" required :min="seedance?4:1" max="15" list="video-durations" step="1"></label>
      </div>
      <datalist id="video-durations"><option v-for="seconds in 15" :key="seconds" :value="seconds" :disabled="seedance && seconds < 4"/></datalist>
      <small>支持 {{ seedance ? 4 : 1 }}–15 秒整数</small>
      <template v-if="model !== 'seedance2.0'">
        <label>种子方式<select v-model="seedMode"><option value="fixed">固定种子</option><option value="random">随机种子</option></select></label>
        <label v-if="seedMode === 'fixed'">固定种子<input v-model.number="seed" required type="number" min="0" max="2147483647" step="1"></label>
      </template>
      <p v-if="formError" role="alert">{{ formError }}</p>
      <button class="studio-submit" :disabled="busy || !prompt.trim() || promptLength > 5000">{{ busy?'提交中…':'生成视频' }}</button>
    </form>
    <section class="studio-panel">
      <header><h2>成片预览</h2><span v-if="job" role="status">{{ states[job.status] }}</span></header>
      <div class="studio-screen">
        <video v-if="video" :src="video" controls playsinline preload="metadata" @error="playbackError = true"/>
        <div v-else><strong>{{ mediaBusy?'正在载入成片':job?states[job.status]:'等待创作' }}</strong><p>{{ mediaError || job?.message || (job?'':'提交后可在这里查看进度与成片。') }}</p><button v-if="mediaError" @click="loadMedia">重新载入</button></div>
      </div>
      <p v-if="playbackError" role="alert">当前浏览器无法播放此 MP4，可下载成片后在本地播放器打开。</p>
      <template v-if="job"><p class="studio-caption">{{ job.params.prompt }}</p><small>{{ models[job.params.model] }} · {{ job.params.duration }} 秒</small></template>
      <a v-if="video" :href="video" :download="'影作-'+selected+'.mp4'">下载成片 ↓</a>
    </section>
  </div>
  <section class="studio-panel studio-history"><header><h2>我的视频任务</h2><button type="button" @click="refresh">刷新</button></header>
    <p v-if="historyError" role="alert">{{ historyError }}</p><p v-else-if="!tasks.length">暂无任务</p>
    <button v-for="t in tasks" :key="t.id" class="studio-row" :aria-pressed="selected===t.id" @click="selected=t.id"><b>{{ t.params.prompt }}</b><small>{{ models[t.params.model] }} · {{ t.params.duration }} 秒</small><span>{{ states[t.status] }}</span></button>
  </section>
</article>
</template>
<style scoped>
.video-studio {
  width: min(1220px,100%);
  margin: auto;
  color: #172f47;
}
.video-studio h1 {
  margin: 0 0 22px;
  font-size: clamp(28px,3vw,40px);
}
.studio-columns {
  display: grid;
  grid-template-columns: minmax(290px,2fr) minmax(0,3fr);
  gap: 20px;
}
.studio-panel {
  min-width: 0;
  background: #fffffff0;
  border: 1px solid #dbe3eb;
  border-radius: 18px;
  padding: clamp(18px,2vw,28px);
  box-shadow: 0 6px 24px #153c6610;
}
.studio-panel h2 {
  margin: 0;
  font-size: 19px;
}
.studio-panel header,.studio-pair {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.studio-panel label {
  display: grid;
  gap: 7px;
  margin: 16px 0;
  font-size: 14px;
  font-weight: 600;
}
.studio-pair label {
  flex: 1;
  min-width: 0;
  margin: 0;
}
.studio-panel :is(select,input,textarea) {
  box-sizing: border-box;
  width: 100%;
  background: #f8fafc;
  border: 1px solid #c6d3df;
  border-radius: 8px;
  padding: 10px;
  font: inherit;
  color: inherit;
}
.studio-panel textarea {
  resize: vertical;
}
.studio-panel button,.studio-panel a {
  cursor: pointer;
  font: inherit;
}
.studio-submit,.studio-panel a {
  display: inline-block;
  color: white;
  background: #21599a;
  border: 0;
  border-radius: 8px;
  padding: 10px 18px;
  text-decoration: none;
  margin-top: 12px;
}
.studio-submit:disabled {
  opacity: .55;
  cursor: default;
}
.studio-screen {
  aspect-ratio: 16/9;
  background: #172d40;
  color: #eef4fa;
  display: grid;
  place-items: center;
  margin: 20px 0 12px;
  border-radius: 12px;
  overflow: hidden;
  text-align: center;
}
.studio-screen video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  min-height: 0;
}
.studio-screen p:empty {
  display: none;
}
.studio-panel small,.studio-history p {
  color: #54677b;
}
.studio-caption {
  overflow-wrap: anywhere;
  white-space: pre-line;
}
.studio-history {
  margin-top: 20px;
}
.studio-history header button {
  background: none;
  border: 0;
  color: #235ea0;
}
.studio-row {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 14px;
  border: 0;
  background: transparent;
  border-top: 1px solid #e0e7ed;
  padding: 13px 8px;
  text-align: left;
  color: inherit;
}
.studio-row:first-of-type {
  margin-top: 16px;
}
.studio-row b {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.studio-row[aria-pressed=true] {
  background: #edf5fc;
}
.studio-panel a {
  display: table;
}
[role=alert] {
  color: #a33731;
}
@media (max-width: 760px) {.studio-columns {
  grid-template-columns: minmax(0,1fr);
}
.studio-row small {
  display: none;
}
}
</style>
