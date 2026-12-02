<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ApiError, request, type Session } from './api'
import {
  dimensions, manualSheet, publicationIssue, robotBodies, robotTypeNames, sampleSheet, sourceLabels,
  type Dimension, type Draft, type DraftJoint, type Parameters,
  type ExampleType, type RobotType, type SavedDraft,
} from './robotBodyDraft'

const props = defineProps<{ session: Session; example?: ExampleType; initialVersion?: SavedDraft }>()
const emit = defineEmits<{ ended: [message: string]; saved: [item: SavedDraft] }>()
const robot = ref<RobotType>(props.example || props.initialVersion?.robot_type || 'other')
const designName = ref(props.initialVersion?.name || '')
const body = props.example ? robotBodies[props.example] : undefined
const sampleDrawingName = props.example ? props.example + '-sample.png' : ''
const sampleSheetName = props.example ? props.example + '-sample.csv' : ''
const drawingName = ref(sampleDrawingName)
const sheetName = ref(sampleSheetName)
const sampleDrawing = ref(!!props.example)
const drawing = ref<File>()
const sheet = ref<File>()
const sheetText = ref<string | null>(props.example ? sampleSheet(props.example) : null)
const originalVersion = ref('')
const savedVersion = ref<SavedDraft>()
const sourceError = ref('')
const preview = ref('')
const uploadDrawing = ref<HTMLInputElement>()
const uploadSheet = ref<HTMLInputElement>()
const draft = ref<Draft>()
const savedSnapshot = ref('')
const baseline = ref<Parameters>({})
const acceptEstimates = ref(false)
const operation = ref<'' | 'reading' | 'analyzing' | 'saving' | 'publishing'>('')
const error = ref('')
const notice = ref('')
let generation = 0
let active = true

const drawingSrc = computed(() => preview.value || (sampleDrawing.value && body ? body.drawing : ''))
const filesAvailable = computed(() => Boolean(drawingSrc.value))
const savedPublication = computed(() => savedVersion.value?.status === 'published' && JSON.stringify(draft.value) === savedSnapshot.value ? savedVersion.value : undefined)
const estimates = computed(() => dimensions.filter(([key]) => draft.value?.parameters?.[key]?.source === 'estimated'))
const issue = computed(() => draft.value ? publicationIssue(draft.value) : '')
const standardWheels = ['front_left_wheel', 'front_right_wheel', 'rear_left_wheel', 'rear_right_wheel']
function continuousWheel(j: DraftJoint) {
  return robot.value === 'wheeled' && standardWheels.includes(j.name) && j.lower === null && j.upper === null && j.axis === 'Y'
}
function jointState(j: DraftJoint) {
  if (continuousWheel(j)) return '连续转动'
  return j.axis === 'unknown' || j.lower === null || j.upper === null ? '待核对' : '参数齐全'
}
function failed(e: unknown) {
  if (e instanceof ApiError && e.status === 401 && active) emit('ended','登录已过期，请重新登录。')
  return e instanceof Error ? e.message : '操作未完成，请重试。'
}
function clearPreview() {
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = ''
}
function changedSource() {
  generation++
  if (!props.example && draft.value) designName.value = draft.value.name
  originalVersion.value = sourceError.value = ''
  draft.value = undefined
  savedVersion.value = undefined
  savedSnapshot.value = ''
  acceptEstimates.value = false
  error.value = notice.value = ''
}
function chooseDrawing(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!['image/png','image/jpeg'].includes(file.type) || file.size > 8 * 1024 * 1024 || !file.size) {
    error.value = '请选择 8 MiB 以内的 PNG 或 JPEG 图纸。'
    return
  }
  clearPreview()
  changedSource()
  if (!sheet.value) {
    sheetName.value = ''
    sheetText.value = null
  }
  if (!props.example && !designName.value.trim()) designName.value = file.name.replace(/\.[^.]+$/, '').slice(0,120)
  drawing.value = file
  sampleDrawing.value = false
  drawingName.value = file.name
  preview.value = URL.createObjectURL(file)
}
async function chooseSheet(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const token = ++generation
  operation.value = 'reading'
  try {
    if (!/\.csv$/i.test(file.name) || !file.size || file.size > 256 * 1024) throw Error('请选择 256 KiB 以内的 CSV 文件。')
    const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    if (token !== generation || !active) return
    if (!text.trim()) throw Error('参数表为空。')
    changedSource()
    sheet.value = file
    sheetText.value = text
    sheetName.value = file.name
  } catch (e) {
    if (token === generation && active) error.value = e instanceof TypeError ? '参数表应使用 UTF-8 编码。' : failed(e)
  } finally { if (active) operation.value = '' }
}
function removeSheet() {
  changedSource()
  sheet.value = undefined
  sheetText.value = null
  sheetName.value = ''
}
function resetSources() {
  if (!props.example) return
  clearPreview()
  changedSource()
  sampleDrawing.value = true
  drawing.value = sheet.value = undefined
  drawingName.value = sampleDrawingName
  sheetName.value = sampleSheetName
  sheetText.value = sampleSheet(props.example)
}
function review(value: Draft) {
  const parameters: Parameters = {}
  for (const [key] of dimensions) {
    const parameter = value.parameters?.[key]
    if (parameter) parameters[key] = { ...parameter }
    else if (robot.value === 'wheeled') parameters[key] = { value: null, source: 'unknown', evidence: '' }
  }
  baseline.value = Object.fromEntries(Object.entries(parameters).map(([key,p]) => [key,{ ...p }]))
  draft.value = {
    name: value.name, robot_type: value.robot_type, sources: [...value.sources], joints: value.joints.map(j => ({ ...j })),
    parameters, model: value.model ?? null, notes: [...(value.notes || [])],
  }
  acceptEstimates.value = false
  savedVersion.value = undefined
  savedSnapshot.value = ''
}
function generate() {
  error.value = notice.value = ''
  if (!filesAvailable.value || operation.value) return
  try {
    const result = sheetText.value === null ? { joints: [], parameters: {} } : manualSheet(sheetText.value)
    const name = designName.value.trim() || (body ? body.name+'草稿' : drawingName.value.replace(/\.[^.]+$/, ''))
    review({ name, robot_type: robot.value, sources: [drawingName.value,sheetName.value].filter(Boolean), ...result })
  } catch (e) {
    error.value = failed(e) + ' 其他格式的工程参数表可使用 Flash 解析。'
  }
}
function currentSheet() {
  return sheet.value || (sheetText.value !== null ? new File([sheetText.value], sheetName.value, { type: 'text/csv' }) : undefined)
}
async function currentDrawing() {
  if (drawing.value) return drawing.value
  if (!sampleDrawing.value || !body) return undefined
  const response = await fetch(body.drawing)
  if (!response.ok) throw Error('未能读取示例图，请重试或重新选图。')
  return new File([await response.blob()], sampleDrawingName, { type: 'image/png' })
}
async function analyze() {
  if (operation.value || !filesAvailable.value) return
  error.value = notice.value = ''
  const token = ++generation
  operation.value = 'analyzing'
  try {
    const table = currentSheet()
    if (table && table.size > 96 * 1024) throw Error('Flash 支持 96 KiB 以内的工程参数表。')
    const image = await currentDrawing()
    if (!active || token !== generation || !image) return
    if (image.size > 8 * 1024 * 1024) throw Error('Flash 支持 8 MiB 以内的 PNG 或 JPEG 图纸。')
    const form = new FormData()
    form.append('drawing', image)
    if (table) form.append('sheet', table)
    form.append('robot_type', robot.value)
    const value = await request<Draft>('/robotics/body-drafts/analyze','POST',form,props.session.access_token,undefined,120000)
    if (!active || token !== generation) return
    review({ ...value, name: designName.value.trim() || value.name })
    notice.value = '已生成解析草稿，请核对来源、估算值和关节方向。'
  } catch (e) {
    if (active && token === generation) error.value = failed(e)
  } finally {
    if (active && token === generation) operation.value = ''
  }
}
function addJoint() {
  const joints = draft.value?.joints
  if (!joints || joints.length >= 128) return
  const missing = robot.value === 'wheeled' && standardWheels.find(name => !joints.some(j => j.name === name))
  joints.push({ name: missing || '', parent: 'base', axis: 'unknown', lower: null, upper: null })
}
function setLimit(j: DraftJoint, side: 'lower' | 'upper', event: Event) {
  const input = event.target as HTMLInputElement
  j[side] = input.value === '' ? null : input.valueAsNumber
}
function setParameter(key: Dimension, event: Event) {
  const input = event.target as HTMLInputElement
  const current = draft.value?.parameters
  if (!current) return
  const original = baseline.value[key]
  const value = input.value === '' ? null : input.valueAsNumber
  if (original && original.value === value) current[key] = { ...original }
  else {
    const provenance = original?.source === 'manual' ? original.evidence : original ?
      '原值 '+(original.value ?? '未知')+'（'+sourceLabels[original.source]+'）'+(original.evidence ? '，'+original.evidence : '') : ''
    current[key] = { value, source: value === null ? 'unknown' : 'manual', evidence: provenance || '人工填写' }
  }
  acceptEstimates.value = false
}
function exportSample() {
  if (!props.example) return
  const url = URL.createObjectURL(new Blob([sampleSheet(props.example)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = sampleSheetName
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}
async function loadSource(item: SavedDraft, kind: 'drawing' | 'sheet', name: string) {
  const url = '/api/v1/robotics/body-drafts/'+encodeURIComponent(item.id)+'/files/'+kind
  const response = await fetch(url, { headers: { Authorization: 'Bearer '+props.session.access_token },
    credentials: 'omit', redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(30000) })
  if (!response.ok) throw new ApiError(response.status,'未能读取已保存的建模资料。')
  const blob = await response.blob()
  return new File([blob], name, { type: blob.type })
}
async function reopen(item: SavedDraft) {
  const token = ++generation
  clearPreview()
  sampleDrawing.value = false
  drawing.value = sheet.value = undefined
  sheetText.value = null
  drawingName.value = item.sources[0] || ''
  sheetName.value = item.sources[1] || ''
  review(item)
  savedVersion.value = item
  savedSnapshot.value = JSON.stringify(draft.value)
  sourceError.value = ''
  originalVersion.value = item.has_files ? item.id : ''
  notice.value = '已打开「'+item.name+'」V'+item.version+'。'
  if (!item.has_files) return
  operation.value = 'reading'
  try {
    const [image, table] = await Promise.all([loadSource(item,'drawing',drawingName.value),
      sheetName.value ? loadSource(item,'sheet',sheetName.value) : undefined])
    const tableText = table ? await table.text() : null
    if (!active || token !== generation) return
    drawing.value = image
    sheet.value = table
    sheetText.value = tableText
    preview.value = URL.createObjectURL(image)
  } catch (e) {
    if (active && token === generation) sourceError.value = failed(e)
  } finally {
    if (active && token === generation) operation.value = ''
  }
}
async function save(status: 'draft' | 'published') {
  if (operation.value || !draft.value) return
  const value = draft.value
  error.value = notice.value = ''
  if (!value.name.trim()) { error.value = '请填写本体名称。'; return }
  if (value.joints.some(j => j.lower !== null && j.upper !== null && j.lower > j.upper)) {
    error.value = '关节下限应小于或等于上限。'
    return
  }
  if (status === 'published' && (issue.value || (estimates.value.length && !acceptEstimates.value))) {
    error.value = issue.value || '请确认采用列表中的估算值。'
    return
  }
  const token = ++generation
  operation.value = status === 'draft' ? 'saving' : 'publishing'
  try {
    const config = { ...value, name: value.name.trim(), status, accept_estimates: status === 'published' && acceptEstimates.value,
      source_version: originalVersion.value || undefined }
    let path = '/robotics/body-drafts'
    let payload: FormData | typeof config = config
    if (!originalVersion.value && (drawing.value || sheet.value)) {
      const image = await currentDrawing()
      if (!image) throw Error('请重新选择设计图后保存。')
      const form = new FormData()
      form.append('draft',JSON.stringify(config))
      form.append('drawing',image)
      const table = currentSheet()
      if (table) form.append('sheet',table)
      path += '/with-files'
      payload = form
    }
    const item = await request<SavedDraft>(path,'POST',payload,props.session.access_token)
    if (!active || token !== generation) return
    review(item)
    emit('saved',item)
    savedVersion.value = item
    originalVersion.value = item.has_files ? item.id : ''
    savedSnapshot.value = JSON.stringify(draft.value)
    notice.value = '已'+(status === 'published' ? '发布' : '保存')+'「'+item.name+'」V'+item.version+'。'
  } catch (e) { if (active && token === generation) error.value = failed(e) }
  finally { if (active && token === generation) operation.value = '' }
}
onMounted(() => { if (props.initialVersion) void reopen(props.initialVersion) })
onBeforeUnmount(() => {
  active = false
  generation++
  clearPreview()
})
</script>
<template>
  <section class="rb-card draft-work">
    <div><h2>{{ example ? '从图纸和参数表建模' : '自定义本体建模' }}</h2>
      <p>{{ example ? '先生成可编辑的草稿，再核对数据、保存版本。' : '选择 PNG 或 JPEG 设计图，添加参数表可补充关节、尺寸和质量。' }}</p>
    </div>
    <div v-if="!example && !draft" class="draft-identity">
      <label>本体名称<input v-model="designName" :disabled="!!operation" maxlength="120" placeholder="例如：巡检机械臂"></label>
      <label>本体类型<select v-model="robot" :disabled="!!operation">
        <option v-for="(label,key) in robotTypeNames" :key="key" :value="key">{{ label }}</option>
      </select></label>
    </div>
    <p v-if="sourceError && initialVersion" role="alert" class="rb-notice error">{{ sourceError }} <button @click="reopen(initialVersion)">重新读取资料</button></p>
    <div class="draft-inputs">
      <figure><img v-if="drawingSrc" :src="drawingSrc" :alt="sampleDrawing && body ? body.subject+'建模示意图' : drawingName">
        <p v-else-if="drawingName">{{ operation === 'reading' ? '正在读取图纸…' : '此处可预览重新选择的原图。' }}</p>
        <button v-else class="draft-empty" :disabled="!!operation" @click="uploadDrawing?.click()">选择设计图<br><small>PNG 或 JPEG · 最大 8 MiB</small></button>
        <figcaption v-if="drawingName">{{ drawingName }} <span v-if="sampleDrawing">· 结构示意</span></figcaption>
      </figure>
      <div class="draft-sources">
        <div><strong>设计图</strong><small>{{ drawingName || '尚未选择' }}</small>
          <button :disabled="!!operation" @click="uploadDrawing?.click()">选择本地设计图</button>
          <input ref="uploadDrawing" type="file" accept="image/png,image/jpeg" hidden @change="chooseDrawing">
        </div>
        <div><strong>工程参数表（可选）</strong><small>{{ sheetName || '尚未选择' }}</small>
          <div class="rb-buttons"><button :disabled="!!operation" @click="uploadSheet?.click()">选择 CSV 参数表</button><button v-if="example" @click="exportSample">下载样例表</button><button v-if="sheet" :disabled="!!operation" @click="removeSheet">移除参数表</button></div>
          <input ref="uploadSheet" type="file" accept=".csv,text/csv" hidden @change="chooseSheet">
        </div>
        <button v-if="example && (!sampleDrawing || sheet || sheetText === null)" :disabled="!!operation" @click="resetSources">恢复示例资料</button>
      </div>
    </div>
    <div class="draft-actions">
      <p>点击「使用 Flash 解析」后，平台会将设计图和已选择的 CSV发送给 DeepSeek 官方服务，用于识别关节、尺寸和证据。</p>
      <div class="rb-buttons"><button class="rb-primary" :disabled="!!operation || !filesAvailable" @click="analyze">{{ operation === 'analyzing' ? 'Flash 正在解析…' : '使用 Flash 解析' }}</button>
        <button :disabled="!!operation || !filesAvailable" @click="generate">{{ sheetText === null ? '手动填写参数' : '从表格生成草稿（本地）' }}</button></div>
    </div>
    <p v-if="error" role="alert" class="rb-notice error">{{ error }}</p>
    <p v-if="notice" role="status" class="rb-notice">{{ notice }}</p>
    <form v-if="draft" @submit.prevent="save('draft')">
      <fieldset :disabled="!!operation">
        <div class="rb-row"><div><h3>核对本体参数</h3><p>{{ draft.model ? '解析模型 · '+draft.model : '人工建模' }}</p></div>
          <label>本体名称<input v-model="draft.name" required pattern=".*\S.*" maxlength="120"></label>
        </div>
        <ul v-if="draft.notes?.length" class="draft-notes" aria-label="解析说明"><li v-for="(note,i) in draft.notes" :key="i">{{ note }}</li></ul>
        <template v-if="robot === 'wheeled' || Object.keys(draft.parameters || {}).length">
          <h4>底盘尺寸与质量</h4>
          <p>底盘中心为原点，+X 向前、+Y 向左、+Z 向上。轴距和轮距均按轮心测量，底盘质量不含车轮。</p>
          <div class="rb-table-wrap"><table class="dimensions-table"><thead><tr><th>参数</th><th>数值</th><th>单位</th><th>来源与依据</th></tr></thead>
            <tbody><tr v-for="[key,label,unit] in dimensions" :key="key"><td>{{ label }}</td>
              <td><input type="number" step="any" :aria-label="label" :value="draft.parameters?.[key]?.value" placeholder="待填写" @input="setParameter(key,$event)"></td>
              <td>{{ unit }}</td><td><strong>{{ sourceLabels[draft.parameters?.[key]?.source || 'unknown'] }}</strong><small>{{ draft.parameters?.[key]?.evidence }}</small></td>
            </tr></tbody></table></div>
        </template>
        <h4>关节树</h4><p>根节点为 base，转角单位为弧度。连续转动的车轮请将上下限留空。</p>
        <div class="rb-table-wrap"><table class="joints-table"><thead><tr><th>关节名称</th><th>父节点</th><th>转轴</th><th>下限</th><th>上限</th><th>状态</th><th>操作</th></tr></thead>
          <tbody><tr v-for="(j,i) in draft.joints" :key="i">
            <td><input v-model.trim="j.name" :aria-label="'关节 '+(i+1)+' 名称'" required maxlength="120"></td>
            <td><input v-model.trim="j.parent" :aria-label="j.name+' 父节点'" required maxlength="120"></td>
            <td><select v-model="j.axis" :aria-label="j.name+' 转轴'"><option value="unknown">待核对</option><option v-for="axis in ['X','Y','Z']" :key="axis">{{ axis }}</option></select></td>
            <td><input :value="j.lower" :aria-label="j.name+' 下限'" type="number" step="any" placeholder="无" @input="setLimit(j,'lower',$event)"></td>
            <td><input :value="j.upper" :aria-label="j.name+' 上限'" type="number" step="any" placeholder="无" @input="setLimit(j,'upper',$event)"></td>
            <td>{{ jointState(j) }}</td>
            <td><button type="button" :aria-label="'删除关节 '+j.name" @click="draft.joints.splice(i,1)">删除</button></td>
          </tr></tbody></table></div>
        <button type="button" class="draft-add" :disabled="draft.joints.length >= 128" @click="addJoint">添加关节</button>
        <p v-if="robot === 'wheeled' && issue" class="draft-issue">{{ issue }}</p>
        <label v-if="robot === 'wheeled' && estimates.length" class="draft-accept"><input v-model="acceptEstimates" type="checkbox">
          我已核对并同意发布时采用估算值（{{ estimates.map(item=>item[1]).join('、') }}）
        </label>
        <div class="draft-save rb-buttons"><button type="submit">{{ operation === 'saving' ? '正在保存…' : '保存草稿版本' }}</button>
          <button v-if="robot === 'wheeled'" type="button" class="rb-primary" :disabled="!!issue || (!!estimates.length && !acceptEstimates)" @click="save('published')">{{ operation === 'publishing' ? '正在发布…' : '发布本体版本' }}</button>
          <a v-if="savedPublication" :href="'/platforms/robotics?body='+encodeURIComponent(savedPublication.id)">在仿真工作台打开 V{{ savedPublication.version }} →</a>
        </div>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.draft-work { display: grid; grid-template-columns: minmax(0,1fr); gap: 16px; }
.draft-identity { display:flex;flex-wrap:wrap;gap:12px; }
.draft-identity label { display:grid;gap:4px;min-width:0; }
.draft-empty { padding:24px 8px; }
.draft-inputs { display: grid; grid-template-columns: minmax(0,1.05fr) minmax(245px,.9fr); gap: 18px; }
.draft-inputs figure { display: grid; align-content: center; min-height: 150px; margin: 0; padding: 10px; border: 1px solid var(--rb-border); border-radius: 8px; background: var(--rb-wash); }
.draft-inputs img { display: block; width: 100%; max-height: 220px; object-fit: contain; }
.draft-inputs figcaption, .draft-work small { display: block; color: var(--rb-muted); font-size: .78rem; line-height: 1.5; overflow-wrap: anywhere; }
.draft-inputs figcaption { padding: 6px 5px 0; }
.draft-sources { display: grid; gap: 12px; align-content: start; justify-items: start; }
.draft-sources strong, .draft-work label { font-size: .85rem; }
.draft-sources small { margin: 2px 0 5px; }
.draft-sources input[hidden] { display: none; }
.draft-saved, .draft-work form, .draft-work select { min-width: 0; max-width: 100%; }
.draft-work form { border-top: 1px solid var(--rb-border); padding-top: 14px; }
.draft-work fieldset { min-width: 0; padding: 0; border: 0; margin: 0; }
.draft-work h4 { margin: 18px 0 0; }
.draft-work .dimensions-table { min-width: 420px; }
.draft-work .joints-table { min-width: 670px; }
.draft-work td { padding: 7px 8px; }
.dimensions-table input { width: 6.5rem; }
.dimensions-table td:last-child { min-width: 7rem; }
.joints-table input { width: 100%; }
.joints-table td:first-child { min-width: 10rem; }
.joints-table td:is(:nth-child(4),:nth-child(5)) input { min-width: 4rem; }
.draft-add { margin-top: 8px; }
.draft-issue { color: #895016; }
.draft-save { margin-top: 14px; }
.draft-work .draft-accept { display: flex; align-items: center; gap: .5rem; margin-top: 14px; }
.draft-accept input { width: auto; }
.draft-notes { padding-left: 1.4rem; overflow-wrap: anywhere; }
@media(max-width:750px) { .draft-inputs { grid-template-columns: minmax(0,1fr); } .draft-inputs figure { min-height: 100px; } }
</style>
