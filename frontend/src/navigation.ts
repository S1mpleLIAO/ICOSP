import { platforms as catalog, type PlatformId } from './platformCatalog'
export const platforms = (Object.keys(catalog) as PlatformId[]).map(key => ({ key, name: catalog[key].name }))
export const defaultPage = 'platforms/compute'
export const management = [
  { path: 'admin/users', name: '用户目录' },
  { path: 'admin/groups', name: '用户组管理' },
  { path: 'admin/group-requests', name: '申请审核' },
] as const
export function platformFor(path: string) {
  return platforms.find(item => path === 'platforms/' + item.key)
}
export function protectedPath(path: string) {
  return path === 'profile' || path === 'my/groups' || !!platformFor(path)
    || management.some(item => item.path === path) || /^admin\/groups\/[A-Za-z0-9_-]+$/.test(path)
}
export function pageTitle(path: string) {
  return platformFor(path)?.name || management.find(item => item.path === path)?.name
    || ({ profile:'个人管理', 'my/groups':'我的用户组', login:'登录账户', register:'注册账户',
      'forgot-password':'找回密码', 'reset-password':'重置密码' } as Record<string,string>)[path] || '用户组详情'
}
