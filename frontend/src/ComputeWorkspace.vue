<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, request, type Session } from './api'
import { computeMenu, computePages, defaultPage } from './navigation'
import { fits, memory, type Pool, type Spec } from './computeJobs'
import ComputeJobForm from './ComputeJobForm.vue'
import ComputeHistory from './ComputeHistory.vue'
import ComputeResourcesAdmin from './ComputeResourcesAdmin.vue'
import './compute-workspace.css'

const props = defineProps<{ path: string; session: Session; admin: boolean }>()
const emit = defineEmits<{ ended: [message: string] }>()
const title = computed(() => computePages.find(item => item.path === props.path)?.name)
const catalog = props.path === defaultPage
const historyPage = props.path === defaultPage+'/jobs'
const manage = props.path.startsWith(defaultPage+'/admin/')
const pools = ref<Pool[]>([])
const specs = ref<Spec[]>([])
const availableSpecs = computed(() => specs.value.filter(spec => spec.enabled && pools.value.some(pool => pool.id === spec.pool_id && pool.enabled)))
const busy = ref(false)
const loaded = ref(false)
const error = ref('')
async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const token = props.session.access_token
    const [poolData,specData] = await Promise.all([
      request<{items:Pool[]}>('/compute/pools','GET',undefined,token),
      request<{items:Spec[]}>('/compute/specs','GET',undefined,token),
    ])
    pools.value = poolData.items
    specs.value = specData.items
    loaded.value = true
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { busy.value = false }
}
function poolFor(spec: Spec) { return pools.value.find(pool => pool.id === spec.pool_id) }
function createUrl(path: string, spec: Spec) { return '/'+defaultPage+'/'+path+'/new?spec='+encodeURIComponent(spec.id) }
onMounted(() => { if (!historyPage) refresh() })
</script>
<template>
  <div class="compute-shell">
    <nav class="details-card compute-menu" aria-label="算力调度导航">
      <h2>算力调度</h2>
      <div v-for="group in computeMenu.filter(item => !item.admin || admin)" :key="group.name" class="compute-menu-group">
        <h3>{{ group.name }}</h3>
        <a v-for="item in group.items" :key="item.path" :href="'/'+item.path" :aria-current="path === item.path ? 'page' : undefined">{{ item.name }}</a>
      </div>
    </nav>
    <div class="compute-content">
      <header class="directory-title"><div><h1>{{ title }}</h1>
        <p v-if="catalog" class="lead">查看资源池的剩余容量，选择运行规格。</p>
        <p v-else-if="historyPage" class="lead">跟踪运行状态，查看日志、资源分配和计算结果。</p>
        <p v-else-if="!manage" class="lead">{{ path.includes('/slurm/') ? '选择规格和计算模板，在本机执行。作业详情中可下载供 sbatch 提交的脚本。' : '选择规格，在本机开通 BusyBox 容器并跟踪运行状态。' }}</p>
      </div><ElButton v-if="!historyPage" :disabled="busy" @click="refresh">刷新资源</ElButton></header>
      <p v-if="error" role="alert" class="notice negative">{{ error }} <button type="button" class="text-button" @click="refresh">重试</button></p>
      <ComputeHistory v-if="historyPage" :session="session" @ended="emit('ended',$event)"/>
      <p v-else-if="!loaded && busy" class="details-card directory-empty" role="status">正在加载资源…</p>
      <template v-else-if="loaded">
        <template v-if="catalog">
          <section class="details-card compute-card">
            <h2>资源池</h2>
            <p v-if="!pools.some(pool => pool.enabled)" class="directory-empty">暂无已启用的资源池。</p>
            <div v-else class="pool-list"><div v-for="pool in pools.filter(p => p.enabled)" :key="pool.id" class="pool-item">
              <h3>{{ pool.name }}</h3>
              <dl><div><dt>可用 CPU</dt><dd><strong>{{ pool.cpu-pool.used_cpu }}</strong> / {{ pool.cpu }} 核</dd></div>
                <div><dt>可用内存</dt><dd><strong>{{ memory(pool.memory_mb-pool.used_memory_mb) }}</strong> / {{ memory(pool.memory_mb) }}</dd></div></dl>
            </div></div>
          </section>
          <section class="details-card compute-card"><h2>可选规格</h2>
            <p v-if="!availableSpecs.length" class="directory-empty">暂无已启用的规格。</p>
            <table v-else class="directory-table compute-table"><caption class="sr-only">资源规格与可用操作</caption>
              <thead><tr><th>规格</th><th>资源池</th><th>CPU / 内存</th><th>当前可用性</th><th>使用规格</th></tr></thead>
              <tbody><tr v-for="spec in availableSpecs" :key="spec.id"><td data-label="规格">{{ spec.name }}</td><td data-label="资源池">{{ poolFor(spec)?.name }}</td>
                <td data-label="资源">{{ spec.cpu }} 核 / {{ memory(spec.memory_mb) }}</td>
                <td data-label="可用性"><span class="status-badge" :class="{off:!fits(poolFor(spec),spec)}">{{ fits(poolFor(spec),spec) ? '可申请' : '需排队' }}</span></td>
                <td data-label="操作"><div class="compute-actions"><a class="table-link" :href="createUrl('containers',spec)">开通容器</a><a class="table-link" :href="createUrl('slurm',spec)">提交作业</a></div></td></tr></tbody>
            </table>
          </section>
        </template>
        <ComputeResourcesAdmin v-else-if="manage && admin" :mode="path.endsWith('/pools') ? 'pools' : 'specs'" :pools="pools" :specs="specs" :session="session" @saved="refresh" @ended="emit('ended',$event)"/>
        <ComputeJobForm v-else-if="!manage" :kind="path.includes('/slurm/') ? 'slurm' : 'container'" :specs="availableSpecs" :pools="pools" :session="session" @refresh="refresh" @ended="emit('ended',$event)"/>
      </template>
    </div>
  </div>
</template>
