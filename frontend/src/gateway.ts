export interface GatewayConfig {
  target_version_id: string
  name: string
  endpoints: { id: string; name: string; enabled: boolean }[]
  limit_per_minute: number
  can_invoke: boolean
}
export interface Invocation {
  call_id: string
  status: string
  endpoint_id: string | null
  error_code: string | null
  created_at: string
  elapsed_ms: number | null
}
export interface Preview {
  call_id: string
  endpoint_id: string
  elapsed_ms: number
  result: { text: string }
}
export const gatewayErrors: Record<string, string> = {
  FORBIDDEN: '当前账户没有调用权限。请联系管理员开通后重试。',
  RATE_LIMITED: '已达到本分钟的调用上限。请在下一分钟重试。',
  NO_ENDPOINT_AVAILABLE: '当前没有可用端点。请联系管理员启用端点后重试。',
  IDEMPOTENCY_CONFLICT: '本次请求标识已用于其他输入。请重新调用。',
}
