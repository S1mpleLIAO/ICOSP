<script setup lang="ts">
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import BrandMark from '../BrandMark.vue'
import { accountArea, areas, type NavArea, type NavGroup, type NavItem, type Variant } from './navData'
import './preview-shell.css'

const props = defineProps<{ variant: Variant; area: NavArea; item: NavItem }>()
const emit = defineEmits<{ select: [areaId: string, itemId: string] }>()
const uid = useId()
const shell = ref<HTMLElement>()
const panel = ref('')
const mobileArea = ref(props.area.id)
const mobileSelection = computed(() => areas.find(entry => entry.id === mobileArea.value) || accountArea)
let trigger: HTMLElement | null = null

const strokes: Record<string, string> = {
  compute: 'M5 4h14v7H5zM5 14h14v6H5zM8 7.5h.1M8 17h.1M15 7.5h1M15 17h1',
  agents: 'M12 3v3m-6 2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2Zm2 5h.1m7.9 0h.1M9 16h6',
  aigc: 'm13 3 1.9 5.1L20 10l-5.1 1.9L13 17l-1.9-5.1L6 10l5.1-1.9L13 3Zm-8 11 .9 2.1L8 17l-2.1.9L5 20l-.9-2.1L2 17l2.1-.9L5 14Z',
  robotics: 'M5 20h12M8 20l2-6-3-5a2 2 0 1 1 3-2l5 3 2-3m-1-1 2-2 3 2-1 3M9 9l4 4-1 7',
  grid: 'M3.5 3.5h7v7h-7zM14 3.5h6.5v7H14zM3.5 14h7v6.5h-7zM14 14h6.5v6.5H14z',
  cube: 'm12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm-8 4.5 8 4.7 8-4.7M12 12v9',
  queue: 'M7 4h12v16H5V6h2M9 3h6v4H9zM8 11h8m-8 4h6',
  flow: 'M4 9h5v6H4zM15 3h5v5h-5zM15 16h5v5h-5zM9 12h3V5.5h3m-3 6.5v6.5h3',
  book: 'M3 5c4-.8 6-.5 9 1.4C15 4.5 17 4.2 21 5v14c-4-.8-6-.5-9 1.4-3-1.9-5-2.2-9-1.4V5Zm9 1.5v14',
  plug: 'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0V8Zm7 10v3',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 6v6l4 2',
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a8 8 0 0 1 16 0v2',
  file: 'M6 3h8l4 4v14H6V3Zm8 0v5h4M9 13h6m-6 4h5',
  arrow: 'm8 10 4 4 4-4', side: 'm9 6 6 6-6 6', check: 'm5 12 4 4L19 6',
  menu: 'M4 6h16M4 12h16M4 18h16',
}
const iconForName: Record<string,string> = {
  '资源目录':'grid','资源池管理':'grid','开通容器实例':'cube','提交 Slurm 作业':'queue','我的作业与实例':'queue',
  Agent:'agents','工作流':'flow','知识库':'book','集成':'plug','网关调用':'plug','我的调用记录':'clock',
  '个人管理':'user','我的用户组':'user','我的资料':'user','算力调度':'compute','智能体':'agents','AIGC 创作':'aigc','具身智能':'robotics',
}
function Icon({ name, label }: {name?: string; label?: string}) {
  const d = strokes[name || ''] || strokes[iconForName[label || '']] || strokes.file
  return h('svg',{ viewBox:'0 0 24 24', width:18,height:18, fill:'none', stroke:'currentColor','stroke-width':1.65,
    'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true',class:'ns-icon'},[h('path',{d})])
}
function close(restore = false) {
  const el = trigger
  panel.value = ''
  trigger = null
  if (restore && el?.isConnected) void nextTick(() => el.focus())
}
function toggle(id: string, event: MouseEvent | KeyboardEvent) {
  if (panel.value === id && event.type !== 'keydown') { close(); return }
  trigger = event.currentTarget as HTMLElement
  if (id === 'mobile') mobileArea.value = props.area.id
  panel.value = id
  if (event.type === 'keydown') void nextTick(() => shell.value?.querySelector<HTMLElement>('.ns-pop button')?.focus())
}
function choose(area: NavArea, item?: NavItem) {
  const dest = item || area.groups.find(group => group.items.length)?.items[0]
  if (!dest) return
  const wasOpen = !!panel.value
  close(wasOpen)
  emit('select',area.id,dest.id)
}
function outside(event: Event) {
  const disclosure = trigger?.closest('.ns-disclosure')
  if (panel.value && event.target instanceof Node && !disclosure?.contains(event.target)) close()
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape' && panel.value) { event.preventDefault(); close(true) }
}
watch(() => props.variant, () => close())
onMounted(() => {
  document.addEventListener('pointerdown',outside)
  document.addEventListener('focusin',outside)
  document.addEventListener('keydown',escape)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown',outside)
  document.removeEventListener('focusin',outside)
  document.removeEventListener('keydown',escape)
})

function GroupMenu({ groups, section, context }: { groups: NavGroup[]; section: NavArea; context: string }) {
  return h('div', {class:'ns-groups'}, groups.map(group => h('section', {key:group.label, class:'ns-group'},[
    group.label ? h('h3', group.label) : null,
    ...group.items.map(it => h('button',{type:'button',key:it.id,class:'ns-entry',
      'aria-current': props.area.id === section.id && props.item.id === it.id ? 'page' : undefined,
      onClick:() => choose(section,it)
    },[h(Icon,{name:it.icon,label:it.label}),h('span', it.label), context === 'popup' && props.area.id === section.id && props.item.id === it.id ? h(Icon,{name:'check'}) : null]))
  ])))
}
</script>

<template>
  <div ref="shell" class="ns" :class="'ns--'+variant">
    <aside v-if="variant === 'rail'" class="ns-rail" aria-label="侧栏">
      <button class="ns-brand" type="button" aria-label="ICOSP 首页" @click="choose(areas[0])"><BrandMark/><b>ICOSP</b></button>
      <nav aria-label="平台导航" class="ns-rail-platforms">
        <h3>平台</h3>
        <button v-for="entry in areas" :key="entry.id" type="button" class="ns-rail-link" :aria-current="area.id === entry.id ? 'true' : undefined" @click="choose(entry)">
          <Icon :name="entry.id" :label="entry.label"/>{{ entry.label }}<Icon v-if="entry.id === area.id" name="side"/>
        </button>
      </nav>
      <nav class="ns-rail-pages" :aria-label="area.label+'页面'"><GroupMenu :groups="area.groups" :section="area" context="side"/></nav>
    </aside>
    <header class="ns-header">
      <button class="ns-brand ns-header-brand" type="button" aria-label="ICOSP 首页" @click="choose(areas[0])"><BrandMark/><b>ICOSP</b></button>
      <span v-if="variant === 'rail'" class="ns-rail-title"><Icon :name="area.id" :label="area.label"/>{{ area.label }}</span>
      <nav v-if="variant !== 'rail'" class="ns-primary" aria-label="平台导航">
        <div v-for="entry in areas" :key="entry.id" class="ns-platform ns-disclosure" :class="{active:entry.id === area.id}">
          <button type="button" class="ns-primary-link" :aria-current="entry.id === area.id ? 'true' : undefined" @click="choose(entry)">{{ entry.label }}</button>
          <template v-if="variant === 'glass' && area.id === entry.id">
            <button type="button" class="ns-caret" :aria-label="area.label+'页面菜单'" :aria-controls="uid+'-pages'" :aria-expanded="panel === 'pages'" @click="toggle('pages',$event)" @keydown.down.prevent="toggle('pages',$event)"><Icon name="arrow"/></button>
            <nav v-if="panel === 'pages'" :id="uid+'-pages'" class="ns-pop ns-pop-pages" :aria-label="area.label+'页面菜单'"><GroupMenu :groups="area.groups" :section="area" context="popup"/></nav>
          </template>
        </div>
      </nav>
      <div class="ns-disclosure ns-mobile">
        <button type="button" class="ns-mobile-trigger" aria-label="平台与页面" :aria-expanded="panel === 'mobile'" :aria-controls="uid+'-mobile'" @click="toggle('mobile',$event)" @keydown.down.prevent="toggle('mobile',$event)">
          <Icon name="menu"/><span>{{ area.label }}</span><Icon name="arrow"/>
        </button>
        <nav v-if="panel === 'mobile'" :id="uid+'-mobile'" class="ns-pop ns-pop-mobile" aria-label="平台与页面">
          <div class="ns-mobile-areas">
            <button v-for="entry in areas" :key="entry.id" type="button" :aria-pressed="mobileSelection.id === entry.id" @click="mobileArea=entry.id"><Icon :name="entry.id" :label="entry.label"/>{{ entry.label }}</button>
          </div>
          <GroupMenu :groups="mobileSelection.groups" :section="mobileSelection" context="popup"/>
        </nav>
      </div>
      <div class="ns-account ns-disclosure">
        <button type="button" class="ns-user" aria-label="演示用户，账户菜单" :aria-controls="uid+'-account'" :aria-expanded="panel === 'account'" @click="toggle('account',$event)" @keydown.down.prevent="toggle('account',$event)">
          <span class="ns-avatar"><Icon name="user"/></span><span>演示用户</span><Icon name="arrow"/>
        </button>
        <nav v-if="panel === 'account'" :id="uid+'-account'" class="ns-pop ns-pop-account" aria-label="账户菜单">
          <GroupMenu :groups="accountArea.groups" :section="accountArea" context="popup"/>
        </nav>
      </div>
    </header>
    <nav v-if="variant === 'compact'" class="ns-secondary" :aria-label="area.label+'页面'">
      <div v-for="group in area.groups" :key="group.label" class="ns-tab-group ns-disclosure">
        <template v-if="group.items.length > 4">
          <button type="button" class="ns-tab" :aria-expanded="panel === group.label" :aria-controls="uid+'-tab-'+area.groups.indexOf(group)" @click="toggle(group.label,$event)" @keydown.down.prevent="toggle(group.label,$event)">
            {{ group.items.find(it=>it.id === item.id)?.label || group.label }}<Icon name="arrow"/>
          </button>
          <div v-if="panel === group.label" :id="uid+'-tab-'+area.groups.indexOf(group)" class="ns-pop ns-pop-pages"><GroupMenu :groups="[group]" :section="area" context="popup"/></div>
        </template>
        <button v-for="it in group.items.length <= 4 ? group.items : []" :key="it.id" class="ns-tab" type="button" :aria-current="it.id === item.id ? 'page' : undefined" @click="choose(area,it)">{{ it.label }}</button>
      </div>
    </nav>
    <aside v-if="variant === 'glass'" class="ns-sidebar">
      <div class="ns-sidebar-title"><span><Icon :name="area.id" :label="area.label"/></span><strong>{{ area.label }}</strong></div>
      <nav :aria-label="area.label+'页面'"><GroupMenu :groups="area.groups" :section="area" context="side"/></nav>
    </aside>
    <div class="ns-content"><slot/></div>
  </div>
</template>
