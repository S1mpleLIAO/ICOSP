<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import { ApiError, request, type Session } from './api'
import { computePages, defaultPage } from './navigation'
import { fits, memory, type ComputeImage, type Pool, type Spec } from './computeJobs'
import ComputeImages from './ComputeImages.vue'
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
const images = ref<ComputeImage[]>([])
const specs = ref<Spec[]>([])
const batchTimeoutSeconds = ref<number>()
const containerImage = ref<string>()
const actions = [
  {title:'开通容器', path:'containers/new', detail:'选择规格与租期，创建本机实例'},
  {title:'提交批作业', path:'slurm/new', detail:'在本机运行计算模板，查看结果'},
  {title:'查看我的运行', path:'jobs', detail:'查看排队、实例到期时间和日志'},
]
const publishedSpecs = computed(() => specs.value.filter(spec => spec.enabled && pools.value.some(pool => pool.id === spec.pool_id && pool.enabled && !pool.draining)))
const availableSpecs = computed(() => publishedSpecs.value.filter(spec => !spec.gpu_count))
const busy = ref(false)
const loaded = ref(false)
const error = ref('')
async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const token = props.session.access_token
    const [poolData,specData,imageData] = await Promise.all([
      request<{items:Pool[]}>('/compute/pools','GET',undefined,token),
      request<{items:Spec[]; batch_timeout_seconds?:number; container_image?:string}>('/compute/specs','GET',undefined,token),
      request<{items:ComputeImage[]}>("/compute/images","GET",undefined,token),
    ])
    images.value = imageData.items
    pools.value = poolData.items
    specs.value = specData.items
    batchTimeoutSeconds.value = specData.batch_timeout_seconds
    containerImage.value = specData.container_image
    loaded.value = true
  } catch (e) {
    const problem = e as ApiError
    if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
    else error.value = problem.message
  } finally { busy.value = false }
}
function poolFor(spec: Spec) { return pools.value.find(pool => pool.id === spec.pool_id) }
function createUrl(path: string, spec: Spec) { return '/'+defaultPage+'/'+path+'/new?spec='+encodeURIComponent(spec.id) }
onMounted(refresh)
</script>
<template>
  <div class="compute-content">
    <header class="directory-title"><div><h1>{{ title }}</h1>
      <p v-if="catalog" class="lead">开通计算环境，或选择规格运行批作业。</p>
      <p v-else-if="historyPage" class="lead">跟踪运行状态，查看日志、资源分配和计算结果。</p>
      <p v-else-if="!manage" class="lead">{{ path.includes('/slurm/') ? '选择规格和计算模板，在本机执行。作业详情中可下载供 sbatch 提交的脚本。' : '选择资源规格、系统镜像和租期。' }}</p>
    </div><ElButton v-if="!historyPage" :disabled="busy" @click="refresh">刷新资源</ElButton></header>
    <p v-if="error" role="alert" class="notice negative">{{ error }} <button type="button" class="text-button" @click="refresh">重试</button></p>
    <ComputeHistory v-if="historyPage" :session="session" :specs="availableSpecs" :pools="pools" @refresh="refresh" @ended="emit('ended',$event)"/>
    <p v-else-if="!loaded && busy" class="details-card directory-empty" role="status">正在加载资源…</p>
    <template v-else-if="loaded">
      <template v-if="catalog">
        <nav class="compute-entry" aria-label="常用操作">
          <a v-for="a in actions" :key="a.path" :href="'/'+defaultPage+'/'+a.path">
            <strong>{{ a.title }} <span aria-hidden="true">→</span></strong><small>{{ a.detail }}</small>
          </a>
        </nav>
        <section class="details-card compute-card">
          <h2>资源池</h2>
          <p v-if="!pools.some(pool => pool.enabled)" class="directory-empty">暂无已启用的资源池。</p>
          <div v-else class="pool-list"><div v-for="pool in pools.filter(p => p.enabled)" :key="pool.id" class="pool-item">
            <div class="job-heading"><h3>{{ pool.name }}</h3><span v-if="pool.draining" class="status-badge off">停止接单</span></div>
            <dl><div v-if="pool.gpu_count"><dt>登记 GPU</dt><dd>{{ pool.gpu_model || 'GPU' }} · {{ pool.gpu_count }} 张（未接入）</dd></div><div><dt>{{ pool.gpu_count ? '登记 CPU' : '可用 CPU' }}</dt><dd><strong>{{ pool.cpu-pool.used_cpu }}</strong> / {{ pool.cpu }} 核</dd></div>
              <div><dt>{{ pool.gpu_count ? '登记内存' : '可用内存' }}</dt><dd><strong>{{ memory(pool.memory_mb-pool.used_memory_mb) }}</strong> / {{ memory(pool.memory_mb) }}</dd></div>
              <div><dt>池内排队</dt><dd>{{ pool.queued_count ?? 0 }} 项</dd></div></dl>
          </div></div>
        </section>
        <section class="details-card compute-card"><h2>产品规格</h2>
          <p v-if="!publishedSpecs.length" class="directory-empty">暂无已启用的规格。</p>
          <table v-else class="directory-table compute-table"><caption class="sr-only">资源规格与可用操作</caption>
            <thead><tr><th>规格</th><th>资源池</th><th>CPU / 内存</th><th>当前可用性</th><th>使用规格</th></tr></thead>
            <tbody><tr v-for="spec in publishedSpecs" :key="spec.id"><td data-label="规格">{{ spec.name }}<small class="spec-subline">{{ spec.gpu_count ? (spec.gpu_model || 'GPU')+' · '+spec.gpu_count+' 张' : 'CPU' }} · {{ spec.scenario }}</small></td><td data-label="资源池">{{ poolFor(spec)?.name }}</td>
              <td data-label="资源">{{ spec.cpu }} 核 / {{ memory(spec.memory_mb) }}</td>
              <td data-label="可用性"><span v-if="spec.gpu_count" class="status-badge off">待接入</span><span v-else class="status-badge" :class="{off:!fits(poolFor(spec),spec)}">{{ fits(poolFor(spec),spec) ? '可提交' : '可排队' }}</span></td>
              <td data-label="操作"><span v-if="spec.gpu_count">仅供查看</span><div v-else class="compute-actions"><a class="table-link" :href="createUrl('containers',spec)">开通容器</a><a class="table-link" :href="createUrl('slurm',spec)">提交批作业</a></div></td></tr></tbody>
          </table>
        </section>
      </template>
      <ComputeImages v-else-if="admin && path.endsWith('/admin/images')" :images="images" :session="session" @saved="refresh" @ended="emit('ended',$event)"/>
      <ComputeResourcesAdmin v-else-if="manage && admin" :mode="path.endsWith('/pools') ? 'pools' : 'specs'" :pools="pools" :specs="specs" :session="session" @saved="refresh" @ended="emit('ended',$event)"/>
      <ComputeJobForm v-else-if="!manage" :images="images.filter(image => image.enabled)" :container-image="containerImage" :batch-timeout-seconds="batchTimeoutSeconds" :kind="path.includes('/slurm/') ? 'slurm' : 'container'" :specs="availableSpecs" :pools="pools" :session="session" @refresh="refresh" @ended="emit('ended',$event)"/>
    </template>
  </div>
</template>
