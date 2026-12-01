import { accountArea as account, workspaceAreas, type WorkspaceArea } from '../workspaceMenu'

export type Variant = 'glass' | 'compact' | 'rail'
export type NavItem = { id: string; label: string; icon?: string }
export type NavGroup = { label: string; items: NavItem[] }
export type NavArea = { id: string; label: string; icon: string; groups: NavGroup[] }

function forPreview(area: WorkspaceArea): NavArea {
  return {
    id: area.id, label: area.name, icon: area.id === 'account' ? 'user' : area.id,
    groups: area.groups.map(group => ({
      label: group.name, items: group.items.map(item => ({
        // Preserve bookmarks created in the original comparison demo.
        id: item.path.replace('?section=', '#'), label: item.name, icon: item.icon,
      })),
    })),
  }
}

export const areas = workspaceAreas(false).map(forPreview)
export const accountArea = forPreview(account)
accountArea.groups[0].items.push({ id: 'demo/sign-out', label: '退出登录' })
