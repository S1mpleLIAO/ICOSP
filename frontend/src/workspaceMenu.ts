import {
  agentHome, agentPages, appEditorRoute, computeMenu, integrationTabs, integrationsHome,
  knowledgeHome, knowledgeRoute, management, platformFor, platforms, roboticsPages, workflowHome,
} from './navigation'
import { platforms as catalog, type PlatformId } from './platformCatalog'

export type WorkspaceLink = { path: string; name: string; icon?: string }
export type WorkspaceGroup = { name: string; items: WorkspaceLink[] }
export type WorkspaceArea = { id: string; name: string; path: string; groups: WorkspaceGroup[] }

export const accountArea: WorkspaceArea = {
  id: 'account', name: '我的账户', path: 'profile',
  groups: [{ name: '账户', items: [
    { path: 'profile', name: '个人管理', icon: 'user' },
    { path: 'my/groups', name: '我的用户组', icon: 'user' },
    { path: 'forgot-password', name: '忘记密码' },
  ] }],
}
export const managementArea: WorkspaceArea = {
  id: 'management', name: '用户管理', path: management[0].path,
  groups: [{ name: '管理', items: [...management] }],
}

function platformGroups(id: PlatformId, admin: boolean): WorkspaceGroup[] {
  const base = 'platforms/' + id
  if (id === 'compute') return computeMenu.filter(group => admin || !group.admin)
  if (id === 'robotics') return [
    {name: '仿真与资产', items: roboticsPages.slice(0, 4)},
    {name: '学习与规划', items: roboticsPages.slice(4)},
  ]
  if (id === 'agents') {
    return [
      { name: '工作台', items: agentPages.filter(page => [agentHome, workflowHome, knowledgeHome].includes(page.path)) },
      { name: '集成', items: Object.entries(integrationTabs).map(([tab, name]) => ({ path: integrationsHome + '/' + tab, name, icon: 'plug' })) },
      { name: '模型网关', items: agentPages.filter(page =>
        [base + '/gateway', base + '/history', base + '/admin/gateway'].includes(page.path) && (!page.admin || admin)) },
    ]
  }
  const creative = id === 'aigc' ? [{ name: '创作', items: [{path: base, name: '视频创作', icon: 'grid'}] }] : []
  return [...creative, { name: '功能导览', items: catalog[id].capabilities.map((entry, index) => ({
    path: base + '?section=' + (index + 1), name: entry.name, icon: 'grid',
  })) }]
}

export function workspaceAreas(admin: boolean): WorkspaceArea[] {
  return platforms.map(({ key, name }) => ({ id: key, name, path: 'platforms/' + key, groups: platformGroups(key, admin) }))
}

export function currentArea(path: string, admin: boolean): WorkspaceArea {
  const product = platformFor(path)
  if (product) return { id: product.key, name: product.name, path: 'platforms/' + product.key, groups: platformGroups(product.key, admin) }
  if (path.startsWith('admin/') && admin) return managementArea
  return accountArea
}

// Platform guides share one business page. Bookmarks select a capability using its one-based position.
export function guideSection(path: string, search: string): number | undefined {
  const id = path === 'platforms/aigc' ? 'aigc' : path === 'platforms/robotics' ? 'robotics' : undefined
  if (!id) return
  const raw = new URLSearchParams(search).get('section') ?? ''
  if (!raw) return
  const section = Number(raw)
  return /^[1-9]\d*$/.test(raw) && section <= catalog[id].capabilities.length ? section : 1
}

export function menuActive(current: string, target: string): boolean {
  const [path, search = ''] = current.split('?')
  const [destination, query] = target.split('?')
  if (query) return path === destination && guideSection(path, search) === Number(new URLSearchParams(query).get('section'))
  if (path === destination) return path !== 'platforms/aigc' || !guideSection(path, search)
  const editor = appEditorRoute(path)
  if (editor) return target === (editor.kind === 'agent' ? agentHome : workflowHome)
  if (knowledgeRoute(path)) return target === knowledgeHome
  if (path.startsWith('admin/groups/')) return target === 'admin/groups'
  return path === 'reset-password' && target === 'forgot-password'
}
