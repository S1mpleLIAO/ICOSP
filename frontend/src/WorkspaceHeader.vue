<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import BrandMark from './BrandMark.vue'
import NavDisclosure from './NavDisclosure.vue'
import WorkspaceNavGroups from './WorkspaceNavGroups.vue'
import WorkspaceNavIcon from './WorkspaceNavIcon.vue'
import { defaultPage } from './navigation'
import { accountArea, currentArea, managementArea, workspaceAreas } from './workspaceMenu'
import type { Profile } from './api'

const props = defineProps<{ path: string; section?: number; profile?: Profile; busy?: boolean }>()
const emit = defineEmits<{ logout: []; navigate: [path: string] }>()
type Menu = 'pages' | 'mobile' | 'account'
const menu = ref<Menu | null>(null)
const mobileAreaId = ref('')
const header = ref<HTMLElement>()
const content = ref<HTMLElement>()
const admin = computed(() => props.profile?.is_superadmin === true)
const active = computed(() => currentArea(props.path, admin.value))
const activePath = computed(() => props.section ? props.path + '?section=' + props.section : props.path)
const platforms = computed(() => workspaceAreas(admin.value))
const primary = computed(() => admin.value ? [...platforms.value, managementArea] : platforms.value)
const mobileArea = computed(() => primary.value.find(area => area.id === mobileAreaId.value) ||
  (mobileAreaId.value === accountArea.id ? accountArea : active.value))
const username = computed(() => props.profile?.username || '账户')
function toggle(name: Menu, open: boolean) {
  if (open) {
    if (name === 'mobile') mobileAreaId.value = active.value.id
    menu.value = name
  } else if (menu.value === name) menu.value = null
}
function outside(event: PointerEvent) {
  if (event.target instanceof Element && (!header.value?.contains(event.target) || !event.target.closest('.nav-disclosure'))) {
    menu.value = null
  }
}
function follow(event: MouseEvent, path: string) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) return
  event.preventDefault()
  menu.value = null
  if ('/' + path !== location.pathname + location.search) emit('navigate', path)
}
function logout() { menu.value = null; emit('logout') }
watch([activePath,admin], () => { menu.value = null })
onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>

<template>
  <div class="wg-shell">
    <a href="#workspace-content" class="wg-skip" @click.prevent="content?.focus()">跳到业务内容</a>
    <header ref="header" class="wg-header">
      <a class="wg-brand wordmark" :href="'/' + defaultPage" aria-label="ICOSP 首页" @click="follow($event,defaultPage)"><BrandMark/>ICOSP</a>
      <nav class="wg-primary" aria-label="主导航">
        <div v-for="area in primary" :key="area.id" class="wg-platform" :class="{ 'is-active': area.id === active.id }">
          <a class="wg-platform-link" :href="'/'+area.path" :aria-current="area.id === active.id ? 'location' : undefined"
            @click="follow($event, area.path)">{{ area.name }}</a>
          <NavDisclosure v-if="area.id === active.id" id="workspace-pages" class="wg-caret" :label="area.name + '页面菜单'"
            :open="menu === 'pages'" @toggle="toggle('pages',$event)">
            <nav :aria-label="area.name + '页面菜单'"><WorkspaceNavGroups :groups="area.groups" :active-path="activePath" @follow="follow"/></nav>
          </NavDisclosure>
        </div>
      </nav>
      <NavDisclosure id="workspace-mobile" class="wg-mobile" label="平台与页面" :open="menu === 'mobile'" @toggle="toggle('mobile',$event)">
        <template #trigger><WorkspaceNavIcon name="menu"/><span>{{ active.name }}</span></template>
        <nav aria-label="平台与页面">
          <div class="wg-mobile-platforms" role="group" aria-label="选择平台">
            <button v-for="area in primary" :key="area.id" type="button" :aria-pressed="mobileArea.id === area.id"
              @click="mobileAreaId = area.id"><WorkspaceNavIcon :name="area.id"/>{{ area.name }}</button>
          </div>
          <WorkspaceNavGroups :groups="mobileArea.groups" :active-path="activePath" @follow="follow"/>
        </nav>
      </NavDisclosure>
      <NavDisclosure id="account-nav" class="wg-account" :label="'账户菜单，' + username" :open="menu === 'account'" @toggle="toggle('account',$event)">
        <template #trigger><span class="wg-avatar" aria-hidden="true">{{ Array.from(username)[0].toUpperCase() }}</span>
          <span class="wg-username" :title="username">{{ username }}</span></template>
        <nav aria-label="账户菜单">
          <WorkspaceNavGroups :groups="accountArea.groups" :active-path="activePath" @follow="follow"/>
          <button type="button" class="wg-logout" :disabled="busy" @click="logout"><WorkspaceNavIcon name="power"/>退出登录</button>
        </nav>
      </NavDisclosure>
    </header>
    <aside class="wg-sidebar">
      <div class="wg-sidebar-title"><span><WorkspaceNavIcon :name="active.id === accountArea.id ? 'user' : active.id === managementArea.id ? 'shield' : active.id"/></span><strong>{{ active.name }}</strong></div>
      <nav :aria-label="active.name + '导航'"><WorkspaceNavGroups :groups="active.groups" :active-path="activePath" @follow="follow"/></nav>
    </aside>
    <div id="workspace-content" ref="content" class="wg-content" tabindex="-1"><slot/></div>
  </div>
</template>
