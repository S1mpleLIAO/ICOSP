<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, request } from './api'
import { moment } from './dateFormat'
import { agentHome } from './navigation'
import { gatewayErrors, type Invocation } from './gateway'

const props = defineProps<{ token: string }>()
const emit = defineEmits<{ ended: [message: string] }>()
const queryPage = Number(new URLSearchParams(location.search).get('page') || 1)
const page = Number.isSafeInteger(queryPage) && queryPage > 0 && queryPage <= 2147483647 ? queryPage : 1
const pageSize = 20
const rows = ref<Invocation[]>()
const total = ref(0)
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const loading = ref(false)
const error = ref('')
function url(n: number) { return '/'+agentHome+'/history'+(n > 1 ? '?page='+n : '') }
async function refresh() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await request<{items: Invocation[]; total: number}>('/invocations?page='+page+'&page_size='+pageSize,'GET',undefined,props.token)
    rows.value = data.items
    total.value = data.total
    if (page > pages.value) location.replace(url(pages.value))
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { loading.value = false }
}
onMounted(refresh)
</script>
<template>
  <section class="details-card compute-card"><div class="job-heading"><h2>调用历史</h2>
    <ElButton :disabled="loading" @click="refresh">刷新记录</ElButton></div>
    <p v-if="error" class="notice negative" role="alert">{{ error }}</p>
    <p v-if="loading && !rows" class="directory-empty" role="status">正在加载调用记录…</p>
    <p v-if="rows && !rows.length" class="jobs-empty">还没有调用记录。<a :href="'/'+agentHome+'/gateway'" class="table-link">前往网关调用</a></p>
    <template v-if="rows?.length">
      <table class="directory-table jobs-table"><caption class="sr-only">我的调用记录</caption>
        <thead><tr><th>调用时间 / 编号</th><th>路由端点</th><th>耗时</th><th>处理结果</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.call_id">
          <td data-label="调用"><div class="name-cell"><time :datetime="row.created_at">{{ moment(row.created_at) }}</time><small>{{ row.call_id }}</small></div></td>
          <td data-label="端点">{{ row.endpoint_id || '未分配' }}</td>
          <td data-label="耗时">{{ row.elapsed_ms == null ? '—' : row.elapsed_ms+' ms' }}</td>
          <td data-label="结果"><div class="name-cell"><span><span class="status-badge" :class="{off:row.status !== 'succeeded'}">{{ row.status === 'succeeded' ? '成功' : row.status === 'denied' ? '已拒绝' : row.status }}</span></span><small v-if="row.error_code">{{ gatewayErrors[row.error_code] || row.error_code }}</small></div></td>
        </tr></tbody>
      </table>
      <footer class="directory-footer"><span>共 {{ total }} 条，每页 {{ pageSize }} 条</span>
        <nav aria-label="调用记录分页"><a v-if="page > 1" class="page-link" :href="url(page-1)">上一页</a>
          <span>第 {{ page }} / {{ pages }} 页</span><a v-if="page < pages" class="page-link" :href="url(page+1)">下一页</a></nav>
      </footer>
    </template>
  </section>
</template>
