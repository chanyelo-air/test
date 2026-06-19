/** 在新浏览器窗口打开独立 Web 终端页（JumpServer Luna 风格） */

const TERMINAL_PENDING_KEY = 'terminal:pendingConnect'

export type TerminalConnectTab = 'terminal' | 'sftp'

export interface TerminalPendingConnect {
  hostId: number
  tab?: TerminalConnectTab
}

/** 同页跳转时可用 sessionStorage 传递（新窗口请用 URL host_id） */
export function setTerminalPendingConnect(pending: TerminalPendingConnect): void {
  sessionStorage.setItem(TERMINAL_PENDING_KEY, JSON.stringify(pending))
}

export function consumeTerminalPendingConnect(): TerminalPendingConnect | null {
  const raw = sessionStorage.getItem(TERMINAL_PENDING_KEY)
  if (!raw) return null
  sessionStorage.removeItem(TERMINAL_PENDING_KEY)
  try {
    const parsed = JSON.parse(raw) as TerminalPendingConnect
    const hostId = Number(parsed?.hostId)
    if (!Number.isFinite(hostId) || hostId <= 0) return null
    return {
      hostId,
      tab: parsed.tab === 'sftp' ? 'sftp' : 'terminal',
    }
  } catch {
    return null
  }
}

export function parseTerminalConnectQuery(search: string): TerminalPendingConnect | null {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search)
  const hostRaw = params.get('host_id')
  if (!hostRaw) return null
  const hostId = Number(hostRaw)
  if (!Number.isFinite(hostId) || hostId <= 0) return null
  return {
    hostId,
    tab: params.get('tab') === 'sftp' ? 'sftp' : 'terminal',
  }
}

export function buildTerminalUrl(options: { hostId?: number; tab?: TerminalConnectTab } = {}): string {
  const params = new URLSearchParams()
  if (options.hostId) params.set('host_id', String(options.hostId))
  if (options.tab === 'sftp') params.set('tab', 'sftp')
  const qs = params.toString()
  return `${window.location.origin}/terminal${qs ? `?${qs}` : ''}`
}

export function openTerminalWindow(options: { hostId?: number; tab?: TerminalConnectTab } = {}) {
  window.open(buildTerminalUrl(options), '_blank', 'noopener')
}
