<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import BrandMark from './BrandMark.vue'
import NavDisclosure from './NavDisclosure.vue'
import { defaultPage, management, platformFor, platforms } from './navigation'
import type { Profile } from './api'
const props = defineProps<{ path: string; profile?: Profile; busy?: boolean }>()
const emit = defineEmits<{ logout: []; navigate: [path: string] }>()
const menu = ref<'products' | 'account' | null>(null)
const header = ref<HTMLElement>()
function toggle(name: 'products' | 'account', open: boolean) {
  if (open) menu.value = name
  else if (menu.value === name) menu.value = null
}
function outside(event: PointerEvent) {
  const el = event.target as Element
  if (!header.value?.contains(el) || !el.closest('.nav-disclosure')) menu.value = null
}
function follow(event: MouseEvent, path: string) {
  if (event.button || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) return
  event.preventDefault()
  menu.value = null
  if (props.path !== path) emit('navigate',path)
}
function logout() { menu.value = null; emit('logout') }
onMounted(() => document.addEventListener('pointerdown',outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown',outside))
</script>
<template>
  <header ref="header" class="workspace-bar">
    <div class="workspace-bar-inner">
      <a :href="'/'+defaultPage" class="wordmark workspace-brand" aria-label="ICOSP 首页" @click="follow($event, defaultPage)"><BrandMark/> ICOSP</a>
      <nav class="primary-nav" aria-label="主导航">
        <NavDisclosure id="products-nav" label="切换平台" :open="menu === 'products'" @toggle="toggle('products',$event)">
          <template #trigger><span class="switch-glyph" aria-hidden="true"><i></i><i></i><i></i><i></i></span>{{ platformFor(path)?.name || '切换平台' }}</template>
          <nav aria-label="平台列表"><a v-for="product in platforms" :key="product.key" :href="'/platforms/'+product.key"
            :aria-current="platformFor(path)?.key === product.key ? 'page' : undefined" @click="follow($event,'platforms/'+product.key)">{{ product.name }}</a></nav>
        </NavDisclosure>
        <a v-if="profile?.is_superadmin" href="/admin/users" class="primary-link" :class="{selected:path.startsWith('admin/')}"
          @click="follow($event,'admin/users')">用户管理</a>
      </nav>
      <NavDisclosure id="account-nav" class="account-disclosure" :label="'账户菜单，'+(profile?.username || '账户')" :open="menu === 'account'" @toggle="toggle('account',$event)">
        <template #trigger><span class="account-initial" aria-hidden="true">{{ (profile?.username || 'U')[0].toUpperCase() }}</span>
          <span class="account-login" :title="profile?.username">{{ profile?.username || '账户' }}</span></template>
        <nav aria-label="账户菜单">
          <a href="/profile" :aria-current="path === 'profile' ? 'page' : undefined" @click="follow($event,'profile')">个人管理</a>
          <a href="/my/groups" :aria-current="path === 'my/groups' ? 'page' : undefined" @click="follow($event,'my/groups')">我的用户组</a>
          <a href="/forgot-password" :aria-current="path === 'forgot-password' ? 'page' : undefined" @click="follow($event,'forgot-password')">忘记密码</a>
          <button type="button" :disabled="busy" @click="logout">退出登录</button>
        </nav>
      </NavDisclosure>
    </div>
    <nav v-if="profile?.is_superadmin && path.startsWith('admin/')" class="management-nav" aria-label="用户管理导航">
      <a v-for="item in management" :key="item.path" :href="'/'+item.path"
        :aria-current="path === item.path || path.startsWith(item.path+'/') ? 'page' : undefined" @click="follow($event,item.path)">{{ item.name }}</a>
    </nav>
  </header>
</template>
