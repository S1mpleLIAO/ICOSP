export interface DirectoryUser {
  id: string
  username: string
  display_name: string
  email: string | null
  enabled: boolean
}
export interface Group { id: string; name: string; member_count: number }
export interface DirectoryPage<T> { items: T[]; total: number; page: number; page_size: number }
export function listing(query: string, page: number, size = 20) {
  return '?' + new URLSearchParams({ q: query, page: String(page), page_size: String(size) })
}
export type ManagementAction = { kind: 'create' } | { kind: 'rename'; group: Group } | { kind: 'add'; group: Group } |
  { kind: 'status'; user: DirectoryUser } | { kind: 'remove'; group: Group; user: DirectoryUser }
