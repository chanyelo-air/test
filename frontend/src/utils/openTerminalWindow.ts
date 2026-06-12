/** 在新浏览器窗口打开独立 Web 终端页（JumpServer Luna 风格） */

const TERMINAL_PENDING_KEY = 'terminal:pendingConnect'

export type TerminalConnectTab = 'terminal' | 'sftp'

export interface TerminalPendingConnect {
  hostId: number
  tab?: TerminalConnectTab
}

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

export function openTerminalWindow(options: { hostId?: number; tab?: TerminalConnectTab } = {}) {
  if (options.hostId) {
    setTerminalPendingConnect({ hostId: options.hostId, tab: options.tab })
  }
  const qs = options.tab === 'sftp' ? '?tab=sftp' : ''
  window.open(`${window.location.origin}/terminal${qs}`, '_blank', 'noopener')
}
