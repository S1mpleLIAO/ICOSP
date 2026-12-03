import { platforms as catalog, type PlatformId } from './platformCatalog'
export const platforms = (Object.keys(catalog) as PlatformId[]).map(key => ({ key, name: catalog[key].name }))
export const defaultPage = 'platforms/compute'
export const computeMenu = [
  { name: '算力资源', items: [{ path: defaultPage, name: '资源目录' }] },
  { name: '作业与实例', items: [
    { path: defaultPage+'/containers/new', name: '开通容器实例' },
    { path: defaultPage+'/slurm/new', name: '提交批作业' },
    { path: defaultPage+'/jobs', name: '我的作业与实例' },
  ] },
  { name: '资源管理', admin: true, items: [
    { path: defaultPage+'/admin/pools', name: '资源池管理' },
    { path: defaultPage+'/admin/specs', name: '产品规格' },
    { path: defaultPage+'/admin/images', name: '镜像管理' },
  ] },
]
export const computePages = computeMenu.flatMap(group => group.items)
export const roboticsHome = 'platforms/robotics'
export const roboticsSections = {
  studio: '仿真工作台', bodies: '机器人本体与快速建模', worlds: '环境与世界实例',
  assets: '动作与策略库', training: '控制训练与微调', planning: '环境认知与任务规划',
} as const
export type RoboticsPage = keyof typeof roboticsSections
export const roboticsPages = (Object.keys(roboticsSections) as RoboticsPage[]).map(key => ({
  key, path: key === 'studio' ? roboticsHome : roboticsHome + '/' + key, name: roboticsSections[key],
}))
export function roboticsRoute(path: string) { return roboticsPages.find(page => page.path === path) }
export const agentHome = 'platforms/agents'
export const knowledgeHome = agentHome + '/knowledge'
export const workflowHome = agentHome + '/workflows'
export const integrationsHome = agentHome + '/integrations'
export const modelsPage = integrationsHome + '/models'
export const integrationTabs = { models: '模型', tools: '工具', 'tools/mcp': 'MCP 服务', 'tools/openapi': 'OpenAPI', 'tools/workflows': '工作流工具', skills: 'Skills', endpoints: '服务端点' } as const
export type IntegrationTab = keyof typeof integrationTabs
export function integrationTab(path: string): IntegrationTab | undefined {
  return (Object.keys(integrationTabs) as IntegrationTab[]).find(tab => path === integrationsHome + '/' + tab)
}
export function canonicalPath(path: string) {
  return path === integrationsHome || path === agentHome + '/models' ? modelsPage : path
}
export function appDirectory(kind: 'agent' | 'workflow') {
  return kind === 'workflow' ? workflowHome : agentHome
}
export function directoryQuery(search: string | null, sort: string | null) {
  const params = new URLSearchParams()
  if (search) params.set('q', search)
  if (sort === 'name') params.set('sort', 'name')
  const value = params.toString()
  return value ? '?' + value : ''
}
export function appPath(kind: 'agent' | 'workflow', id: string) {
  return (kind === 'workflow' ? workflowHome : agentHome + '/apps') + '/' + encodeURIComponent(id)
}
export function appEditorRoute(path: string) {
  const match = path.match(/^platforms\/agents\/(apps|workflows)\/([A-Za-z0-9_-]+)$/)
  if (!match) return
  const kind = match[1] === 'apps' ? 'agent' as const : 'workflow' as const
  return { kind, id: match[2] === 'new' ? undefined : match[2], title: (match[2] === 'new' ? '新建' : '编辑') + (kind === 'agent' ? ' Agent' : '工作流') }
}
export function knowledgeRoute(path: string) {
  if (path === knowledgeHome) return { view: 'list' as const }
  if (path === knowledgeHome + '/new') return { view: 'new' as const }
  const match = path.match(/^platforms\/agents\/knowledge\/([A-Za-z0-9_-]+)(\/documents\/new)?$/)
  if (match && match[1] !== 'new') return { view: match[2] ? 'add' as const : 'detail' as const, id: match[1] }
}
export const agentPages: { path: string; name: string; admin?: boolean }[] = [
  { path: agentHome, name: 'Agent' },
  { path: workflowHome, name: '工作流' },
  { path: knowledgeHome, name: '知识库' },

  ...Object.entries(integrationTabs).map(([tab, label]) => ({ path: integrationsHome + '/' + tab, name: '集成 · ' + label })),
  { path: agentHome + '/gateway', name: '网关调用' },
  { path: agentHome + '/history', name: '我的调用记录' },
  { path: agentHome + '/admin/gateway', name: '网关管理', admin: true },
]
export const management = [
  { path: 'admin/users', name: '用户目录' },
  { path: 'admin/groups', name: '用户组管理' },
  { path: 'admin/group-requests', name: '申请审核' },
] as const
export function platformFor(path: string) {
  return platforms.find(item => path === 'platforms/' + item.key || (item.key === 'compute' && computePages.some(page => page.path === path))
    || (item.key === 'robotics' && !!roboticsRoute(path)) || (item.key === 'agents' && (agentPages.some(page => page.path === path) || !!appEditorRoute(path) || !!knowledgeRoute(path))))
}
export function protectedPath(path: string) {
  return path === 'profile' || path === 'my/groups' || !!platformFor(path)
    || management.some(item => item.path === path) || /^admin\/groups\/[A-Za-z0-9_-]+$/.test(path)
}
export function pageTitle(path: string) {
  const knowledge = knowledgeRoute(path)
  if (knowledge) return { list: '知识库', new: '创建知识库', add: '添加文档', detail: '知识库详情' }[knowledge.view]
  return roboticsRoute(path)?.name || appEditorRoute(path)?.title || agentPages.find(item => item.path === path)?.name || computePages.find(item => item.path === path)?.name || platformFor(path)?.name || management.find(item => item.path === path)?.name
    || ({ profile:'个人管理', 'my/groups':'我的用户组', login:'登录账户', register:'注册账户',
      'forgot-password':'找回密码', 'reset-password':'重置密码' } as Record<string,string>)[path] || '用户组详情'
}
