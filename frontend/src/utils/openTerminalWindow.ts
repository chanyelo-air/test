/** 在新浏览器窗口打开独立 Web 终端页（JumpServer Luna 风格） */
export function openTerminalWindow(query: Record<string, string | undefined> = {}) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value) params.set(key, value)
  }
  const qs = params.toString()
  const url = `${window.location.origin}/terminal${qs ? `?${qs}` : ''}`
  window.open(url, '_blank', 'noopener')
}
