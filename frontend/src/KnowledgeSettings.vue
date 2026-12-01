<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { request, type ApiError } from './api'
import { modelsPage } from './navigation'
import { basePath, embeddingModels, retrievalFrom, type BaseDetail, type EmbeddingModel } from './knowledge'
import KnowledgeRetrievalFields from './KnowledgeRetrievalFields.vue'

const props = defineProps<{ base: BaseDetail; token: string }>()
const emit = defineEmits<{ saved: [value: BaseDetail]; ended: [message: string] }>()
const options = ref<EmbeddingModel[]>([])
const name = ref(props.base.name)
const description = ref(props.base.description)
const model = ref(props.base.model_id)
const settings = ref(retrievalFrom(props.base))
const error = ref('')
const feedback = ref('')
const loading = ref(false)
const busy = ref(false)
const modelChanged = computed(() => model.value !== props.base.model_id)
const rebuild = computed(() => modelChanged.value && props.base.document_count > 0)
const rebuilding = computed(() => props.base.pending_mode != null && ['queued','indexing'].includes(props.base.status))
function report(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
  else error.value = problem.message
}
async function load() {
  loading.value = true
  error.value = ''
  try { options.value = await embeddingModels(props.token) }
  catch (e) { report(e) }
  finally { loading.value = false }
}
function fill(base: BaseDetail) {
  name.value = base.name
  description.value = base.description
  model.value = base.model_id
  settings.value = retrievalFrom(base)
}
watch(() => props.base.model_id, () => fill(props.base))
watch(model, value => { if (!value) settings.value.mode = 'fulltext' })

async function save() {
  if (busy.value || !name.value.trim()) return
  const changes: Record<string,unknown> = {}
  if (modelChanged.value) changes.model_id = model.value
  if (name.value.trim() !== props.base.name) changes.name = name.value.trim()
  if (description.value.trim() !== props.base.description) changes.description = description.value.trim()
  for (const [field, value] of Object.entries(settings.value)) {
    if (value !== props.base[field as keyof BaseDetail]) changes[field] = value
  }
  if (!Object.keys(changes).length) { feedback.value = '当前设置已保存。'; return }
  if (modelChanged.value) changes.mode = settings.value.mode
  const willRebuild = rebuild.value
  busy.value = true
  error.value = feedback.value = ''
  try {
    const base = await request<BaseDetail>(basePath(props.base.id),'PATCH',changes,props.token)
    emit('saved',base)
    fill(base)
    feedback.value = willRebuild ? '已开始重建索引。完成后将启用所选模型。' : '知识库设置已保存。'
  } catch (e) { report(e) }
  finally { busy.value = false }
}
onMounted(load)
</script>
<template>
  <form class="details-card kb-card kb-form" @submit.prevent="save">
    <h2>知识库设置</h2>
    <p v-if="error" role="alert" class="notice negative">{{ error }} <button v-if="!options.length" type="button" class="text-button" @click="load">重新加载模型</button></p>
    <p v-if="rebuilding" role="status" class="kb-muted">正在重建索引，完成后可继续修改配置。</p>
    <fieldset class="kb-form" :disabled="busy || loading || rebuilding">
      <label class="kb-field">知识库名称<input v-model.trim="name" required maxlength="80"></label>
      <label class="kb-field">描述（选填）<textarea v-model="description" rows="2" maxlength="1000"></textarea></label>
      <label class="kb-field">Embedding 模型
        <select v-model="model"><option :value="null">不使用向量模型</option>
          <option v-if="base.model_id && !options.some(m => m.id === base.model_id)" :value="base.model_id">{{ base.model_id }}</option>
          <option v-for="m in options" :key="m.id" :value="m.id">{{ m.name }}</option>
        </select>
      </label>
      <a v-if="!options.length && !loading" :href="'/'+modelsPage">管理模型</a>
      <p v-if="rebuild" class="kb-muted">保存后将使用新配置重建 {{ base.document_count }} 份文档的索引。已有索引将持续提供检索，直到重建成功。</p>
      <KnowledgeRetrievalFields v-model="settings" :has-model="!!model"/>
      <div class="kb-actions"><button class="el-button el-button--primary" type="submit">{{ busy ? '正在保存…' : rebuild ? '保存并重建索引' : '保存设置' }}</button></div>
    </fieldset>
    <p v-if="feedback" role="status" class="kb-muted">{{ feedback }}</p>
  </form>
</template>
<style scoped src="./knowledge.css"></style>
