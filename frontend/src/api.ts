export interface Session {
  access_token: string
  user_id: string
  expires_at: string
}

export interface Profile {
  username: string
  user_id: string
  verified_email: string | null
  is_superadmin: boolean
  profile_rev: number
  display_name: string
  full_name: string | null
  phone: string | null
  organization: string | null
  department: string | null
  avatar_ref: string | null
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public code = '', public field = '', public requestId = '') {
    super(message)
  }
}

export async function request<T>(path: string, method = 'GET', data?: unknown, token?: string, extraHeaders?: HeadersInit, timeoutMs?: number): Promise<T> {
  const headers = new Headers(extraHeaders)
  headers.set('Accept','application/json')
  const uploading = data instanceof FormData
  if (data !== undefined && !uploading) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', 'Bearer ' + token)
  let response: Response
  try {
    response = await fetch('/api/v1' + path, {
      method, headers, body: uploading ? data : data === undefined ? undefined : JSON.stringify(data),
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(timeoutMs ?? (uploading ? 120000 : 20000)),
    })
  } catch {
    throw new ApiError(0, '暂时无法连接服务器。请检查网络后重试。')
  }
  if (response.status === 204) return undefined as T
  const payload = await response.json().catch(() => null)
  if (!response.ok || payload?.error) {
    const error = payload?.error
    const toolError = /^(MCP_|OPENAPI_|AGENT_TOOL_|WORKFLOW_)/.test(error?.code ?? '')
    const fallback = response.status >= 500 ? '服务暂时不可用，请稍后重试。' : '请求未能完成，请重试。'
    const message = (response.status < 500 || toolError) && typeof error?.message === 'string' ? error.message : fallback
    throw new ApiError(response.status, message, error?.code, error?.field, payload?.request_id)
  }
  if (!payload || !('data' in payload)) throw new ApiError(500, '服务返回的数据不完整，请稍后重试。')
  return payload.data as T
}

const sessionKey = 'icosp.session.v1'
export const sessionDraftPrefix = 'icosp.draft.v1.'
export function storeSession(session: Session | null) {
  try {
    // Signing in starts a fresh session, including when a different account uses this tab.
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(sessionDraftPrefix)) sessionStorage.removeItem(key)
    }
    if (session) sessionStorage.setItem(sessionKey, JSON.stringify(session))
    else sessionStorage.removeItem(sessionKey)
  } catch { /* The current tab can still use its in-memory session. */ }
}

export function readSession(): Session | null {
  try {
    const session: Session = JSON.parse(sessionStorage.getItem(sessionKey) || 'null')
    if (session?.access_token && session.user_id && Date.parse(session.expires_at) > Date.now()) return session
  } catch { /* Storage can be disabled in a private tab. */ }
  storeSession(null)
  return null
}

export function consumeChallenge(): {purpose: 'register' | 'reset'; token: string} | null {
  const match = location.hash.match(/^#(register|reset)\?(.*)$/)
  if (!match) return null
  const token = new URLSearchParams(match[2]).get('token') || ''
  history.replaceState(history.state, '', location.pathname + location.search)
  return {purpose: match[1] as 'register' | 'reset', token}
}

export function newKey() {
  // getRandomValues also works on the development server's HTTP LAN origin.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes,b => b.toString(16).padStart(2,'0')).join('')
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-')
}
