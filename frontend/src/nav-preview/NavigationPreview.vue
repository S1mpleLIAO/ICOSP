<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import PreviewContent from './PreviewContent.vue'
import PreviewShell from './PreviewShell.vue'
import { areas, accountArea, type Variant } from './navData'
import './comparison.css'

const options: { id: Variant; name: string; detail: string }[] = [
  { id: 'glass', name: '浮层玻璃', detail: '顶部切换平台，左侧展开业务菜单。' },
  { id: 'compact', name: '双层页签', detail: '平台和业务上下排列，留出完整内容宽度。' },
  { id: 'rail', name: '深色侧栏', detail: '平台和业务集中在左侧，便于逐项浏览。' },
]
const menu = [...areas, accountArea].flatMap(area => area.groups.flatMap(group =>
  group.items.map(item => ({ area, item }))))
const startPage = 'platforms/compute/jobs'

function readLocation() {
  const params = new URLSearchParams(location.search)
  const option = options.find(entry => entry.id === params.get('style')) || options[0]
  const selection = menu.find(entry => entry.item.id === params.get('page')) || menu.find(entry => entry.item.id === startPage)!
  return { variant: option.id, page: selection.item.id }
}

const state = ref(readLocation())
const selected = computed(() => menu.find(entry => entry.item.id === state.value.page)!)
const option = computed(() => options.find(entry => entry.id === state.value.variant)!)
const frame = ref<HTMLElement>()

function change(variant: Variant, page: string) {
  if (variant === state.value.variant && page === state.value.page) return
  const url = new URL(location.href)
  url.searchParams.set('style', variant)
  if (page === startPage) url.searchParams.delete('page')
  else url.searchParams.set('page', page)
  history.pushState(null, '', url)
  sync()
}

function select(areaId: string, itemId: string) {
  if (menu.some(entry => entry.area.id === areaId && entry.item.id === itemId)) change(state.value.variant, itemId)
}

function sync() {
  const lastPage = state.value.page
  state.value = readLocation()
  document.title = option.value.name + ' · ' + selected.value.item.label + ' · ICOSP 导航对比'
  if (state.value.page !== lastPage) void nextTick(() => frame.value?.scrollTo(0, 0))
}

function focusOptions() {
  document.querySelector<HTMLElement>('#compare-options [aria-pressed="true"]')?.focus()
}

function focusContent() {
  document.getElementById('demo-content')?.focus()
}

onMounted(() => { sync(); window.addEventListener('popstate', sync) })
onBeforeUnmount(() => window.removeEventListener('popstate', sync))
</script>
<template>
  <div class="demo-layout">
    <a class="demo-skip" href="#demo-content" @click.prevent="focusContent">跳到业务内容</a>
    <a class="demo-skip" href="#compare-options" @click.prevent="focusOptions()">跳到方案选择</a>
    <div ref="frame" class="demo-frame">
      <PreviewShell :variant="state.variant" :area="selected.area" :item="selected.item" @select="select">
        <main id="demo-content" tabindex="-1">
          <PreviewContent :area="selected.area" :item="selected.item" @select="select"/>
        </main>
      </PreviewShell>
    </div>
    <footer class="demo-comparison" aria-label="导航方案对比">
      <strong class="demo-label">导航对比</strong>
      <div id="compare-options" class="demo-options" role="group" aria-label="选择导航方案">
        <button v-for="(entry, i) in options" :key="entry.id" type="button" :aria-pressed="state.variant === entry.id"
          :aria-label="entry.name" @click="change(entry.id, state.page)">
          <span class="layout-icon" :class="'li-'+entry.id" aria-hidden="true"><i></i><b></b></span>
          <span><small aria-hidden="true">{{ ['A', 'B', 'C'][i] }}</small>{{ entry.name }}</span>
        </button>
      </div>
      <p class="demo-detail" aria-live="polite">{{ option.detail }}</p>
    </footer>
  </div>
</template>
