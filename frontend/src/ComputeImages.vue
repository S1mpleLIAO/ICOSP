<script setup lang="ts">
import { computed, ref } from 'vue'
import { ApiError, request, type Session } from './api'
import type { ComputeImage } from './computeJobs'

const props = defineProps<{ images: ComputeImage[]; session: Session }>()
const emit = defineEmits<{ saved: []; ended: [message:string] }>()
const families = computed(() => [...new Set(props.images.map(image => image.family))])
const saving = ref('')
const error = ref('')
async function toggle(image: ComputeImage) {
  saving.value = image.tag
  error.value = ''
  try {
    await request('/compute/images/'+encodeURIComponent(image.tag),'PATCH',{enabled:!image.enabled},props.session.access_token)
    emit('saved')
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { saving.value = '' }
}
</script>
<template>
  <p class="job-caption">启用的版本可在开通容器时选择。当前仅记录镜像选择，本机实例使用 BusyBox 运行。</p>
  <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
  <section v-for="family in families" :key="family" class="details-card compute-card">
    <h2>{{ family }}</h2>
    <table class="directory-table compute-table">
      <thead><tr><th>系统版本</th><th>镜像标签</th><th>申请状态</th><th>操作</th></tr></thead>
      <tbody><tr v-for="image in images.filter(item => item.family === family)" :key="image.tag">
        <td data-label="版本">{{ image.family }} {{ image.version }}</td><td data-label="标签"><code>{{ image.tag }}</code></td>
        <td data-label="状态">{{ image.enabled ? '已启用' : '已停用' }}</td>
        <td data-label="操作"><button class="text-button" type="button" :disabled="!!saving" @click="toggle(image)">{{ image.enabled ? '停用' : '启用' }}</button></td>
      </tr></tbody>
    </table>
  </section>
</template>
