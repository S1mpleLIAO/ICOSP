<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { kindLabel, memory, states, type Job } from '../computeJobs'
import { platforms, type PlatformId } from '../platformCatalog'
import type { NavArea, NavItem } from './navData'

const props = defineProps<{ area: NavArea; item: NavItem }>()
const emit = defineEmits<{ select: [areaId: string, itemId: string] }>()
const isJobs = computed(() => props.item.id === 'platforms/compute/jobs')
const group = computed(() => props.area.groups.find(g => g.items.some(entry => entry.id === props.item.id)))
const catalog = computed(() => platforms[props.area.id as PlatformId])
const capability = computed(() => catalog.value?.capabilities.find(c => c.name === props.item.label))
const siblings = computed(() => props.area.groups.map(g => ({
  label: g.label,
  items: g.items.filter(entry => entry.id !== props.item.id),
})).filter(g => g.items.length))
const overview = computed(() => props.item.id === 'platforms/' + props.area.id)

type PreviewJob = Pick<Job, 'id' | 'name' | 'kind' | 'cpu' | 'memory_mb'> & {
  state: 'running' | 'accepted' | 'succeeded'
  submitted: string
  pool: string
}
const jobs: PreviewJob[] = [
  { id: 'SL-0618', name: '向量索引构建', kind: 'slurm', state: 'running', cpu: 16, memory_mb: 32768, submitted: '10:42', pool: 'CPU 通用池' },
  { id: 'CT-0617', name: '推理开发环境', kind: 'container', state: 'running', cpu: 8, memory_mb: 16384, submitted: '10:16', pool: '交互开发池' },
  { id: 'SL-0616', name: '语料批量预处理', kind: 'slurm', state: 'accepted', cpu: 16, memory_mb: 32768, submitted: '09:58', pool: 'CPU 通用池' },
  { id: 'SL-0615', name: '多核性能基准', kind: 'slurm', state: 'succeeded', cpu: 32, memory_mb: 65536, submitted: '09:31', pool: 'CPU 通用池' },
  { id: 'CT-0614', name: '数据集校验环境', kind: 'container', state: 'succeeded', cpu: 4, memory_mb: 8192, submitted: '09:05', pool: '交互开发池' },
  { id: 'SL-0613', name: '日志切片归档', kind: 'slurm', state: 'succeeded', cpu: 4, memory_mb: 8192, submitted: '08:47', pool: 'CPU 通用池' },
]
const statusKeys = ['running', 'accepted', 'succeeded'] as const
const statusFilter = ref<PreviewJob['state'] | 'all'>('all')
const query = ref('')
const expandedId = ref('')
const visible = computed(() => {
  const term = query.value.trim().toLocaleLowerCase()
  return jobs.filter(job => (statusFilter.value === 'all' || job.state === statusFilter.value)
    && (job.name + ' ' + job.id).toLocaleLowerCase().includes(term))
})
const icons = {
  running: 'M4 13h4l3-8 3 14 3-8h3',
  accepted: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 5v5l3 2',
  succeeded: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm-4 9 2.5 2.5 5.5-6',
  slurm: 'M3 6.5h18v12H3z M6.5 10l2.5 2.5-2.5 2.5 M12 15h5',
  container: 'M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3Zm-8 4.5 8 4.5 8-4.5M12 12v9',
  prime_count: 'M6 6h12v12H6z M3 9h3m-3 5h3m12-5h3m-3 5h3M9 3v3m5-3v3M9 18v3m5-3v3',
}
const samples: Record<string, { label: string; value: string }[]> = {
  'profile': [{ label: '显示名称', value: '演示用户' }, { label: '用户名', value: 'demo_user' }],
  'my/groups': [{ label: '用户组', value: '算力研发组' }, { label: '成员身份', value: '组成员' }],
  'forgot-password': [{ label: '验证方式', value: '已绑定的邮箱' }, { label: '邮箱示例', value: 'demo@example.com' }],
  'platforms/compute': [{ label: '资源池', value: 'CPU 通用池' }, { label: '可选规格', value: '16 核 CPU · 32 GiB' }],
  'platforms/compute/containers/new': [{ label: '实例名称', value: '推理开发环境' }, { label: '资源规格', value: '8 核 CPU · 16 GiB' }],
  'platforms/compute/slurm/new': [{ label: '作业名称', value: '多核性能基准' }, { label: '作业模板', value: 'CPU 基准计算' }],
  'platforms/agents': [{ label: 'Agent 名称', value: '算力助手' }, { label: '已连接工具', value: '查询我的作业' }],
  'platforms/agents/workflows': [{ label: '工作流', value: '作业状态摘要' }, { label: '步骤', value: '输入 → 查询作业 → 输出' }],
  'platforms/agents/knowledge': [{ label: '知识库', value: '算力平台使用指南' }, { label: '资料', value: '作业提交与资源规格说明' }],
}
const facts = computed(() => samples[props.item.id] ?? (capability.value ? [
  {label: '输入', value: capability.value.input}, {label: '输出', value: capability.value.output},
] : []))
function toggleStatus(key: PreviewJob['state']) {
  statusFilter.value = statusFilter.value === key ? 'all' : key
  expandedId.value = ''
}
function resetList() {
  query.value = ''
  statusFilter.value = 'all'
  expandedId.value = ''
}
watch(() => props.item.id, resetList)
</script>

<template>
  <article class="preview-document">
    <p class="preview-crumb" aria-label="当前位置">
      <span>{{ area.label }}</span>
      <svg aria-hidden="true" viewBox="0 0 16 16"><path d="m6 4 4 4-4 4"/></svg>
      <span>{{ group && group.label !== item.label ? group.label : item.label }}</span>
    </p>
    <header class="preview-heading">
      <h1>{{ item.label }}</h1><span class="sample-indicator">示例数据</span>
    </header>

    <template v-if="isJobs">
      <div class="preview-totals" role="group" aria-label="按运行状态筛选">
        <button v-for="key in statusKeys" :key="key" type="button" :class="['stat-cell', key]" :aria-pressed="statusFilter === key" @click="toggleStatus(key)">
          <span class="stat-title"><svg aria-hidden="true" viewBox="0 0 24 24"><path :d="icons[key]"/></svg>{{ states[key] }}</span>
          <strong>{{ jobs.filter(job => job.state === key).length }}</strong>
        </button>
      </div>

      <section class="preview-sheet" aria-labelledby="demo-records">
        <header class="sheet-tools">
          <div class="sheet-title"><h2 id="demo-records">运行记录</h2><span aria-live="polite">{{ visible.length }} 条</span></div>
          <label class="preview-search">
            <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M10.5 3.5a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm5 12 5 5"/></svg>
            <input v-model="query" type="search" aria-label="搜索名称或编号" placeholder="搜索名称或编号">
          </label>
        </header>
        <p v-if="statusFilter !== 'all'" class="filter-summary">
          已筛选：{{ states[statusFilter] }}
          <button type="button" @click="statusFilter = 'all'">查看全部</button>
        </p>
        <table class="preview-table">
          <thead><tr><th scope="col">作业 / 实例名称</th><th scope="col" class="resource-col">资源配置</th><th scope="col">状态</th><th scope="col" class="time-col">提交时间</th></tr></thead>
          <tbody>
            <template v-for="job in visible" :key="job.id">
              <tr class="job-row">
                <td><button class="record-button" type="button" :aria-expanded="expandedId === job.id" :aria-controls="'record-' + job.id" @click="expandedId = expandedId === job.id ? '' : job.id">
                  <span :class="['record-icon', job.kind]"><svg aria-hidden="true" viewBox="0 0 24 24"><path :d="icons[job.kind]"/></svg></span>
                  <span class="record-text"><b>{{ job.name }}</b><small>{{ kindLabel(job.kind) }} · {{ job.id }}</small></span>
                </button></td>
                <td class="resource-col">{{ job.cpu }} 核 · {{ memory(job.memory_mb) }}</td>
                <td><span :class="['status-pill', job.state]"><i aria-hidden="true"></i>{{ states[job.state] }}</span></td>
                <td class="time-col">{{ job.submitted }}</td>
              </tr>
              <tr v-show="expandedId === job.id" :id="'record-' + job.id" class="record-detail"><td colspan="4">
                <dl><div><dt>作业编号</dt><dd>{{ job.id }}</dd></div><div><dt>资源池</dt><dd>{{ job.pool }}</dd></div><div><dt>规格</dt><dd>{{ job.cpu }} 核 CPU / {{ memory(job.memory_mb) }}</dd></div><div><dt>提交时间</dt><dd>{{ job.submitted }}</dd></div></dl>
              </td></tr>
            </template>
          </tbody>
        </table>
        <div v-if="!visible.length" class="empty-result" role="status">没有匹配的作业或实例。<button type="button" @click="resetList">清除筛选</button></div>
      </section>
    </template>

    <section v-else-if="item.id === 'demo/sign-out'" class="preview-sheet return-sheet" aria-label="退出预览">
      <h2>已离开演示工作台</h2>
      <button type="button" @click="emit('select', 'compute', 'platforms/compute/jobs')">返回演示工作台</button>
    </section>

    <template v-else>
      <p v-if="capability || (overview && catalog)" class="area-intro">{{ capability?.description || catalog?.summary }}</p>
      <dl v-if="facts.length" class="preview-facts"><div v-for="field in facts" :key="field.label"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></div></dl>
      <section v-if="siblings.length" class="preview-sheet related-sheet" aria-label="相关页面">
        <h2>相关页面</h2>
        <div v-for="part in siblings" :key="part.label" class="related-group">
          <h3>{{ part.label }}</h3><div class="related-items"><button v-for="entry in part.items" :key="entry.id" type="button" @click="emit('select', area.id, entry.id)">{{ entry.label }}<span aria-hidden="true">›</span></button></div>
        </div>
      </section>
      <section v-else-if="catalog && !facts.length" class="preview-sheet related-sheet" aria-label="平台功能">
        <h2>平台功能</h2>
        <details v-for="c in catalog.capabilities" :key="c.name"><summary>{{ c.name }}</summary><p>{{ c.description }}</p></details>
      </section>
    </template>
  </article>
</template>

<style scoped src="./preview-content.css"></style>
