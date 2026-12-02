<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{label: string; files: File[]; max: number; audio?: boolean}>()
const emit = defineEmits<{change: [files: File[]]}>()
const warning = ref('')
const previews = ref<string[]>([])
const accept = computed(() => props.audio ? '.wav,audio/wav,audio/x-wav' : 'image/png,image/jpeg,image/webp')
watch(() => props.files, files => {
  previews.value.forEach(URL.revokeObjectURL)
  previews.value = props.audio ? [] : files.map(file => URL.createObjectURL(file))
  warning.value = ''
}, {immediate:true})
onBeforeUnmount(() => previews.value.forEach(URL.revokeObjectURL))
function add(files: File[]) {
  if (!files.length) return
  const merged = props.max === 1 ? files : [...props.files,...files]
  const limit = props.audio ? 8 : 12
  if (merged.length > props.max) warning.value = '最多选择 ' + props.max + ' 个文件'
  else if (files.some(f => !f.size || f.size > limit * 1048576)) warning.value = '单个文件须有内容且不得超过 ' + limit + ' MiB'
  else if (!props.audio && merged.reduce((n,f)=>n+f.size,0) > 48 * 1048576) warning.value = '图片合计最多 48 MiB'
  else emit('change',merged)
}
function choose(event: Event) {
  const input = event.target as HTMLInputElement
  add(Array.from(input.files || []))
  input.value = ''
}
</script>
<template>
  <div class="picker" @dragover.prevent @drop.prevent="add(Array.from($event.dataTransfer?.files || []))">
    <label>{{ label }}（{{ files.length }}/{{ max }}）
      <input type="file" :accept="accept" :multiple="max>1" @change="choose">
    </label>
    <ul v-if="files.length">
      <li v-for="(file,i) in files" :key="i"><img v-if="previews[i]" :src="previews[i]" alt=""><span>{{ file.name }}</span>
        <button type="button" :aria-label="'移除 '+file.name" @click="emit('change',files.filter((_,n)=>n!==i))">移除</button>
      </li>
    </ul>
    <p v-if="warning" role="alert">{{ warning }}</p>
  </div>
</template>
<style scoped>
.picker { border:1px dashed #aebfce; border-radius:10px; padding:12px; margin-top:12px; background:#f7fafc }
label { display:grid; gap:8px; font-weight:600 }
input { width:100%; min-width:0 }
ul { list-style:none; margin:8px 0 0; padding:0 }
li { display:flex; align-items:center; gap:8px; margin-top:5px }
li span { overflow-wrap:anywhere; flex:1; min-width:0 }
img { width:48px; height:40px; object-fit:contain }
button { border:0; background:transparent; color:#245e94; cursor:pointer }
[role=alert] { color:#a23330 }
</style>
