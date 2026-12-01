import { platforms as catalog, type PlatformId } from './platformCatalog'
export const platforms = (Object.keys(catalog) as PlatformId[]).map(key => ({ key, name: catalog[key].name }))
export const defaultPage = 'platforms/compute'
export const computeMenu = [
  { name: '算力资源', items: [{ path: defaultPage, name: '资源目录' }] },
  { name: '作业与实例', items: [
    { path: defaultPage+'/containers/new', name: '开通容器实例' },
    { path: defaultPage+'/slurm/new', name: '提交 Slurm 作业' },
    { path: defaultPage+'/jobs', name: '我的作业与实例' },
  ] },
  { name: '资源管理', admin: true, items: [
    { path: defaultPage+'/admin/pools', name: '资源池管理' },
    { path: defaultPage+'/admin/specs', name: '规格管理' },
  ] },
]
export const computePages = computeMenu.flatMap(group => group.items)
export const agentHome = 'platforms/agents'
export const knowledgeHome = agentHome + '/knowledge'
export const modelsPage = agentHome + '/models'
export function knowledgeRoute(path: string) {
  if (path === knowledgeHome) return { view: 'list' as const }
  if (path === knowledgeHome + '/new') return { view: 'new' as const }
  const match = path.match(/^platforms\/agents\/knowledge\/([A-Za-z0-9_-]+)(\/documents\/new)?$/)
  if (match && match[1] !== 'new') return { view: match[2] ? 'add' as const : 'detail' as const, id: match[1] }
}
export const agentPages = [
  { path: agentHome, name: '我的应用' },
  { path: knowledgeHome, name: '知识库' },
  { path: modelsPage, name: '模型管理' },
  { path: agentHome + '/gateway', name: '网关调用' },
  { path: agentHome + '/history', name: '我的调用记录' },
  { path: agentHome + '/admin/gateway', name: '网关管理', admin: true },
]
export const newAgentApp = agentHome + '/apps/new'
export function agentAppId(path: string) {
  const match = path.match(/^platforms\/agents\/apps\/([A-Za-z0-9_-]+)$/)
  return path !== newAgentApp && match ? match[1] : undefined
}
export function agentEditorTitle(path: string) {
  if (path === newAgentApp) return '新建应用'
  if (agentAppId(path)) return '编辑应用'
}
export const management = [
  { path: 'admin/users', name: '用户目录' },
  { path: 'admin/groups', name: '用户组管理' },
  { path: 'admin/group-requests', name: '申请审核' },
] as const
export function platformFor(path: string) {
  return platforms.find(item => path === 'platforms/' + item.key || (item.key === 'compute' && computePages.some(page => page.path === path))
    || (item.key === 'agents' && (agentPages.some(page => page.path === path) || !!agentEditorTitle(path) || !!knowledgeRoute(path))))
}
export function protectedPath(path: string) {
  return path === 'profile' || path === 'my/groups' || !!platformFor(path)
    || management.some(item => item.path === path) || /^admin\/groups\/[A-Za-z0-9_-]+$/.test(path)
}
export function pageTitle(path: string) {
  const knowledge = knowledgeRoute(path)
  if (knowledge) return { list: '知识库', new: '创建知识库', add: '添加文档', detail: '知识库详情' }[knowledge.view]
  return agentEditorTitle(path) || agentPages.find(item => item.path === path)?.name || computePages.find(item => item.path === path)?.name || platformFor(path)?.name || management.find(item => item.path === path)?.name
    || ({ profile:'个人管理', 'my/groups':'我的用户组', login:'登录账户', register:'注册账户',
      'forgot-password':'找回密码', 'reset-password':'重置密码' } as Record<string,string>)[path] || '用户组详情'
}
