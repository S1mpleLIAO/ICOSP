<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import VideoFilePicker from './VideoFilePicker.vue'
import { ApiError, request, type Session } from './api'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ ended: [message: string] }>()
const models: Record<string,string> = { 'video-fast':'H3 极速版', 'video-cinema-a':'H3 影视 A', 'video-cinema-b':'H3 影视 B', 'seedance2.0':'Seedance 2.0', 'seedance2.5':'Seedance 2.5' }
const states: Record<string,string> = {pending:'等待提交',queued:'排队中',in_progress:'生成中',completed:'已完成',failed:'失败'}
type VideoParameters = {
  mode?: Mode
  model: string
  prompt: string
  duration: number
  soundscape?: string
  music?: string
  width?: number
  height?: number
  aspect_ratio?: string
  resolution?: string
  seed?: number
  inputs?: {role: string; mime: string; sha256: string}[]
}
type Job = {id:string; params:VideoParameters; status:string; message:string; created_at:string}
const materialNames: Record<string,string> = {
  reference_images:'参考图片', reference_audio:'参考音频', first_image:'首帧图片', last_image:'尾帧图片'
}
const modeNames = {text:'文生视频', reference:'参考素材生视频', frames:'首尾帧生成'} as const
type Mode = keyof typeof modeNames
const mode = ref<Mode>('text')
const images = ref<File[]>([]), audios = ref<File[]>([])
const first = ref<File[]>([]), last = ref<File[]>([])
const files = computed<[string,File][]>(() => {
  const groups: [string,File[]][] = mode.value === 'reference'
    ? [['reference_images',images.value],['reference_audio',audios.value]]
    : mode.value === 'frames' ? [['first_image',first.value],['last_image',last.value]] : []
  return groups.flatMap(([role,items])=>items.map(file=>[role,file] as [string,File]))
})
function swapFrames() {
  const previous = first.value
  first.value = last.value
  last.value = previous
}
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
function supportsSeed(modelId: string, generationMode: Mode = 'text') {
  return modelId !== 'seedance2.0' && !(modelId.startsWith('seedance') && generationMode === 'frames')
}
const seedSupported = computed(() => supportsSeed(model.value, mode.value))
const materialHint = computed(() => {
  if (mode.value === 'text') return ''
  if (mode.value === 'reference') {
    if (model.value === 'seedance2.0' && !images.value.length) return 'Seedance 2.0 需要至少一张参考图'
    if (!files.value.length) return '请选择参考图片或 WAV 音频'
  } else {
    if (seedance.value && !first.value.length) return '此模型需要首帧，可同时提供尾帧'
    if (!files.value.length) return '请至少选择一张关键帧'
  }
  return ''
})
const tasks = ref<Job[]>([]), selected = ref(''), busy = ref(false), mediaBusy = ref(false)
const job = computed(() => tasks.value.find(x => x.id === selected.value))
const detailDialog = ref<HTMLDialogElement>()
const detailPlayer = ref<HTMLElement>()
const player = ref<HTMLVideoElement>()
const detailOpen = ref(false)
function openDetails(id: string) {
  player.value?.pause()
  selected.value = id
  detailOpen.value = true
  detailDialog.value?.showModal()
}
function closeDetails() {
  player.value?.pause()
  detailOpen.value = false
}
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
    if (!job.value) {
      detailDialog.value?.close()
      selected.value = data.items[0]?.id || ''
    }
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
  if (busy.value || !prompt.value.trim() || promptLength.value > 5000 || materialHint.value) return
  const [width,height] = size.value.split('x').map(Number)
  const params = {model:model.value, prompt:prompt.value.trim(), duration:duration.value,
    ...(seedance.value ? {aspect_ratio:ratio.value} : {width,height}),
    ...(soundscape.value.trim() ? {soundscape:soundscape.value.trim()} : {}),
    ...(music.value.trim() ? {music:music.value.trim()} : {}),
    ...(seedSupported.value && seedMode.value==='fixed' && seed.value!=='' ? {seed:Number(seed.value)} : {})}
  let path = '/aigc/videos'
  let data: typeof params | FormData = params
  let body = JSON.stringify(params)
  if (mode.value !== 'text') {
    const form = new FormData()
    form.append('mode',mode.value)
    form.append('parameters',body)
    for (const [role,file] of files.value) form.append(role,file)
    body = JSON.stringify([params,mode.value,files.value.map(([role,f])=>[role,f.name,f.size,f.lastModified])])
    data = form
    path += '/materials'
  }
  if (pending?.body !== body) pending = {body,key:newKey()}
  try { sessionStorage.setItem(storageKey, JSON.stringify(pending)) } catch { /* in-memory key retained */ }
  busy.value = true; formError.value = ''
  try {
    const task = await request<Job>(path,'POST',data,props.session.access_token,{'Idempotency-Key':pending!.key})
    pending = undefined
    try { sessionStorage.removeItem(storageKey) } catch { /* optional storage */ }
    if (!alive) return
    tasks.value = [task,...tasks.value.filter(x=>x.id!==task.id)]
    selected.value = task.id
    await refresh()
  } catch(e) {
    if (e instanceof ApiError && e.status === 409) pending = undefined
    if (alive) formError.value = errorMessage(e)
  }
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
  <h1>视频创作</h1>
  <div class="studio-columns">
    <form class="studio-panel" @submit.prevent="submit">
      <h2>创作参数</h2>
      <label>生成方式<select v-model="mode"><option v-for="(name,key) in modeNames" :key="key" :value="key">{{ name }}</option></select></label>
      <label>影作模型<select v-model="model"><option v-for="(name,key) in models" :key="key" :value="key">{{ name }}</option></select></label>
      <template v-if="mode === 'reference'">
        <VideoFilePicker label="参考图片" :files="images" :max="9" @change="images=$event"/>
        <small>PNG、JPEG、WebP 静态图，每张最多 12 MiB，合计 48 MiB。</small>
        <VideoFilePicker label="参考音频" :files="audios" :max="3" audio @change="audios=$event"/>
        <small>PCM WAV，每段最多 8 MiB、15 秒。{{ model==='seedance2.0' ? '每段至少 2 秒，合计最多 15 秒，须搭配参考图。' : '' }}</small>
      </template>
      <template v-if="mode === 'frames'">
        <VideoFilePicker label="首帧图片" :files="first" :max="1" @change="first=$event"/>
        <VideoFilePicker label="尾帧图片" :files="last" :max="1" @change="last=$event"/>
        <button type="button" :disabled="!first.length && !last.length" @click="swapFrames">交换首尾帧</button>
      </template>
      <small v-if="materialHint" role="status">{{ materialHint }}</small>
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
      <template v-if="seedSupported">
        <label>种子方式<select v-model="seedMode"><option value="fixed">固定种子</option><option value="random">随机种子</option></select></label>
        <label v-if="seedMode === 'fixed'">固定种子<input v-model.number="seed" required type="number" min="0" max="2147483647" step="1"></label>
      </template>
      <p v-if="formError" role="alert">{{ formError }}</p>
      <button class="studio-submit" :disabled="busy || !prompt.trim() || promptLength > 5000 || !!materialHint">{{ busy?'提交中…':'生成视频' }}</button>
    </form>
    <Teleport v-if="detailPlayer" :to="detailPlayer" :disabled="!detailOpen">
    <section class="studio-panel studio-preview">
      <header><h2>成片预览</h2><span v-if="job" role="status">{{ states[job.status] }}</span></header>
      <div class="studio-screen">
        <video v-if="video" ref="player" :src="video" controls playsinline preload="metadata" @error="playbackError = true"/>
        <div v-else><strong>{{ mediaBusy?'正在载入成片':job?states[job.status]:'等待创作' }}</strong><p>{{ mediaError || job?.message || (job?'':'提交后可在这里查看进度与成片。') }}</p><button v-if="mediaError" @click="loadMedia">重新载入</button></div>
      </div>
      <p v-if="playbackError" role="alert">当前浏览器无法播放此 MP4，可下载成片后在本地播放器打开。</p>
      <template v-if="job && !detailOpen"><p class="studio-caption">{{ job.params.prompt }}</p><small>{{ models[job.params.model] }} · {{ job.params.duration }} 秒</small></template>
      <a v-if="video" :href="video" :download="'影作-'+selected+'.mp4'">下载成片 ↓</a>
    </section>
    </Teleport>
  </div>
  <section class="studio-panel studio-history"><header><h2>我的视频任务</h2><button type="button" @click="refresh">刷新</button></header>
    <p v-if="historyError" role="alert">{{ historyError }}</p><p v-else-if="!tasks.length">暂无任务</p>
    <button v-for="t in tasks" :key="t.id" class="studio-row" type="button" aria-haspopup="dialog" :class="{selected:selected===t.id}" @click="openDetails(t.id)"><b>{{ t.params.prompt }}</b><small>{{ modeNames[t.params.mode || 'text'] }} · {{ models[t.params.model] }} · {{ t.params.duration }} 秒</small><span>{{ states[t.status] }}</span><span class="row-chevron" aria-hidden="true">›</span></button>
  </section>
  <dialog ref="detailDialog" class="studio-detail" aria-labelledby="video-detail-title" @close="closeDetails">
    <header class="detail-header">
      <h2 id="video-detail-title">视频任务详情</h2>
      <button type="button" autofocus @click="detailDialog?.close()">关闭</button>
    </header>
    <div class="detail-layout">
      <div ref="detailPlayer" class="detail-player"></div>
      <section v-if="detailOpen && job" class="detail-settings">
        <h3>生成参数</h3>
        <dl>
          <div><dt>生成方式</dt><dd>{{ modeNames[job.params.mode || 'text'] }}</dd></div>
          <div><dt>影作模型</dt><dd>{{ models[job.params.model] || job.params.model }}</dd></div>
          <div><dt>时长</dt><dd>{{ job.params.duration }} 秒</dd></div>
          <div v-if="job.params.aspect_ratio"><dt>画幅</dt><dd>{{ job.params.aspect_ratio }}</dd></div>
          <div v-if="job.params.resolution"><dt>分辨率</dt><dd>{{ job.params.resolution }}</dd></div>
          <div v-if="job.params.width && job.params.height"><dt>输出尺寸</dt><dd>{{ job.params.width }} × {{ job.params.height }}</dd></div>
          <div><dt>种子</dt><dd>{{ job.params.seed != null ? '固定种子 · ' + job.params.seed : supportsSeed(job.params.model, job.params.mode) ? '随机种子' : '模型自动设置' }}</dd></div>
          <div class="wide"><dt>画面描述</dt><dd>{{ job.params.prompt }}</dd></div>
          <div class="wide"><dt>声音描述</dt><dd>{{ job.params.soundscape || '未填写' }}</dd></div>
          <div class="wide"><dt>配乐描述</dt><dd>{{ job.params.music || '未填写' }}</dd></div>
        </dl>
        <details v-if="job.params.inputs?.length">
          <summary>输入素材（{{ job.params.inputs.length }}）</summary>
          <ol><li v-for="(input, index) in job.params.inputs" :key="index">
            {{ materialNames[input.role] || input.role }} · {{ input.mime }}
            <small>SHA-256 · {{ input.sha256 }}</small>
          </li></ol>
        </details>
      </section>
    </div>
  </dialog>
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
.studio-row.selected, .studio-row:hover {
  background: #edf5fc;
}
.studio-panel a {
  display: table;
}
.row-chevron { color: #52718d; font-size: 20px; }
.studio-detail {
  box-sizing: border-box;
  width: min(1020px, calc(100% - 24px));
  max-height: 88dvh;
  padding: clamp(18px, 3vw, 32px);
  border: 1px solid #dbe3eb;
  border-radius: 18px;
  color: inherit;
  overflow: auto;
  overscroll-behavior: contain;
}
.studio-detail::backdrop { background: #142b4599; }
.detail-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 24px; }
.detail-header h2, .detail-settings h3 { margin: 0; }
.detail-header button {
  font: inherit; color: #21599a; padding: 6px 12px;
  background: #edf5fc; border: 0; border-radius: 6px; cursor: pointer;
}
.detail-layout { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 24px; }
.detail-player .studio-preview { padding: 0; border: 0; box-shadow: none; }
.detail-player .studio-screen { margin-top: 12px; }
.detail-settings dl { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 16px; }
.detail-settings .wide { grid-column: 1 / -1; }
.detail-settings dt, .detail-settings small { color: #54677b; font-size: .875rem; }
.detail-settings dd { margin: 4px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.detail-settings summary { cursor: pointer; }
.detail-settings small { display: block; overflow-wrap: anywhere; }
@media (max-width: 760px) { .detail-layout { grid-template-columns: minmax(0,1fr); } }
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
