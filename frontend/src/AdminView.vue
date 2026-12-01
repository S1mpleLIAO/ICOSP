<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import DirectoryDialog from './DirectoryDialog.vue'
import { ApiError, request, type Session } from './api'
import { listing, type DirectoryUser, type Group, type DirectoryPage, type ManagementAction } from './directory'
const props = defineProps<{ path: string; session: Session }>()
const emit = defineEmits<{ ended: [message?: string]; denied: [] }>()
const kind = props.path === 'admin/users' ? 'users' : props.path === 'admin/groups' ? 'groups' : 'members'
const groupId = kind === 'members' ? props.path.split('/')[2] : ''
const group = ref<Group>()
const users = ref<DirectoryUser[]>([])
const groups = ref<Group[]>([])
const params = new URLSearchParams(location.search)
const query = params.get('q')?.trim().slice(0,254) || ''
const draftQuery = ref(query)
const parsedPage = Number(params.get('page') || 1)
const page = Number.isInteger(parsedPage) && parsedPage >= 1 && parsedPage <= 2_147_483_647 ? parsedPage : 1
const pageSize = 20
const total = ref(0)
const pages = computed(() => Math.max(1,Math.ceil(total.value/pageSize)))
const loaded = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const action = ref<ManagementAction>()
let active = true
const section = kind === 'groups' ? '用户组' : kind === 'users' ? '用户' : '成员'
const heading = computed(() => kind === 'users' ? '用户管理' : kind === 'groups' ? '用户组' : group.value?.name || '用户组详情')
const path = '/' + props.path
function pageUrl(number: number) {
  const search = new URLSearchParams()
  if (query) search.set('q',query)
  if (number > 1) search.set('page',String(number))
  return path + (search.size ? '?' + search : '')
}
function failure(e: unknown) {
  const problem = e as ApiError
  if (problem.status === 401) emit('ended','登录已过期，请重新登录。')
  else if (problem.status === 403) emit('denied')
  else error.value = problem.message
}
async function refresh() {
  if (busy.value) return
  error.value = ''
  busy.value = true
  loaded.value = false
  const token = props.session.access_token
  try {
    const suffix = listing(query,page,pageSize)
    if (kind === 'groups') {
      const data = await request<DirectoryPage<Group>>('/groups'+suffix,'GET',undefined,token)
      if (!active) return
      groups.value = data.items
      total.value = data.total
    } else if (kind === 'members') {
      const base = '/groups/'+encodeURIComponent(groupId)
      const [details, members] = await Promise.all([request<Group>(base,'GET',undefined,token),
        request<DirectoryPage<DirectoryUser>>(base+'/members'+suffix,'GET',undefined,token)])
      if (!active) return
      group.value = details
      document.title = details.name + ' · 用户组 · ICOSP'
      users.value = members.items
      total.value = members.total
    } else {
      const data = await request<DirectoryPage<DirectoryUser>>('/users'+suffix,'GET',undefined,token)
      if (!active) return
      users.value = data.items
      total.value = data.total
    }
    if (page > pages.value) { location.replace(pageUrl(pages.value)); return }
    loaded.value = true
  } catch (e) { if (active) failure(e) }
  finally { busy.value = false }
}
function saved(message: string, createdId?: string) {
  action.value = undefined
  if (createdId) { location.assign('/admin/groups/'+encodeURIComponent(createdId)); return }
  notice.value = message
  refresh()
}
function search() {
  const value = draftQuery.value.trim()
  location.assign(path + (value ? '?' + new URLSearchParams({q:value}) : ''))
}
function clearSearch() {
  draftQuery.value = ''
  if (query) search()
  else document.getElementById('directory-q')?.focus()
}
onMounted(refresh)
onBeforeUnmount(() => { active = false })
</script>
<template>
  <div>
    <main class="profile-main directory-main">
        <a v-if="kind === 'members'" class="text-button back-link" href="/admin/groups">← 返回用户组</a>
        <div class="directory-title"><div><h1>{{ heading }}</h1>
          <p class="lead">{{ kind === 'users' ? '查找平台账户，管理用户的登录状态。' : kind === 'groups' ? '组织平台用户，维护用户组及其成员。' : group ? '共 ' + group.member_count + ' 名成员' : '查看用户组和成员。' }}</p></div>
          <ElButton v-if="kind === 'groups'" type="primary" :disabled="busy" @click="action={kind:'create'}">创建用户组</ElButton>
          <ElButton v-if="group" :disabled="busy" @click="action={kind:'rename',group}">修改组名</ElButton>
        </div>
        <p v-if="error" class="notice negative" role="alert">{{ error }} <button class="text-button" type="button" @click="refresh">重试</button></p>
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <section v-if="kind !== 'members' || group" class="details-card directory-card" :aria-label="section+'列表'">
          <div class="list-tools"><h2>{{ section }}列表</h2>
            <ElButton v-if="group" type="primary" :disabled="busy" @click="action={kind:'add',group}">添加成员</ElButton></div>
          <form class="directory-search" novalidate role="search" @submit.prevent="search">
            <label class="sr-only" for="directory-q">搜索{{ section }}</label>
            <input id="directory-q" v-model="draftQuery" type="search" maxlength="254" :placeholder="kind === 'groups' ? '搜索组名' : '搜索用户名、昵称或邮箱'"/>
            <ElButton native-type="submit">搜索</ElButton>
            <button v-if="draftQuery || query" class="text-button" type="button" @click="clearSearch">清除</button>
          </form>
          <p v-if="busy" class="directory-empty" role="status">正在加载{{ section }}…</p>
          <template v-if="loaded">
            <p v-if="!total" class="directory-empty">{{ query ? '没有匹配的' + section + '。' : '暂无' + section + '。' }}</p>
            <table v-else-if="kind === 'groups'" class="directory-table"><caption class="sr-only">用户组列表</caption>
              <thead><tr><th scope="col">组名</th><th scope="col">成员人数</th><th scope="col">操作</th></tr></thead>
              <tbody><tr v-for="row in groups" :key="row.id">
                <td data-label="组名"><a :href="'/admin/groups/'+encodeURIComponent(row.id)" class="table-link">{{ row.name }}</a></td>
                <td data-label="成员人数">{{ row.member_count }}</td>
                <td data-label="操作"><button class="text-button" type="button" @click="action={kind:'rename',group:row}">修改组名</button></td>
              </tr></tbody>
            </table>
            <table v-else class="directory-table"><caption class="sr-only">{{ section }}列表</caption>
              <thead><tr><th scope="col">用户</th><th scope="col">邮箱</th><th scope="col">状态</th><th scope="col">操作</th></tr></thead>
              <tbody><tr v-for="user in users" :key="user.id">
                <td data-label="用户"><div class="name-cell"><strong>{{ user.display_name }}</strong><small>{{ user.username }}</small></div></td>
                <td data-label="邮箱">{{ user.email || '未绑定' }}</td>
                <td data-label="状态"><span class="status-badge" :class="{off:!user.enabled}">{{ user.enabled ? '已启用' : '已停用' }}</span></td>
                <td data-label="操作"><button v-if="kind === 'users' && user.id !== session.user_id" class="text-button" type="button" @click="action={kind:'status',user}">{{ user.enabled ? '停用' : '启用' }}</button>
                  <button v-else-if="group" class="text-button" type="button" @click="action={kind:'remove',group,user}">移出</button>
                  <span v-else class="subtle">当前账户</span></td>
              </tr></tbody>
            </table>
            <div class="directory-footer"><span>共 {{ total }} {{ kind === 'groups' ? '个用户组' : '人' }}</span>
              <nav v-if="pages > 1" aria-label="列表分页">
                <a v-if="page > 1" class="page-link" :href="pageUrl(page-1)">上一页</a><span>{{ page }} / {{ pages }}</span>
                <a v-if="page < pages" class="page-link" :href="pageUrl(page+1)">下一页</a></nav></div>
          </template>
        </section>
        <p v-else-if="busy && kind === 'members'" role="status">正在加载用户组…</p>
    </main>
    <DirectoryDialog v-if="action" :action="action" :token="session.access_token" @close="action=undefined" @saved="saved"
      @denied="emit('denied')" @ended="emit('ended','登录已过期，请重新登录。')"/>
  </div>
</template>
