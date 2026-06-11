/** 解析后端 ISO 时间（SQLite 等可能返回无时区的 UTC 字符串） */
export function parseApiDate(value?: string | null): Date | null {
  if (!value) return null
  const s = value.trim()
  if (!s) return null
  // 无时区后缀的 ISO → 按 UTC 解析，避免浏览器当本地时间导致差 8 小时
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(s)) {
    return new Date(`${s}Z`)
  }
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/.test(s)) {
    return new Date(`${s.replace(' ', 'T')}Z`)
  }
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? null : d
}

let platformTimezone = 'Asia/Shanghai'

/** 由平台 branding 接口加载后设置，与「全局配置 → 平台配置 → 系统时区」一致 */
export function setPlatformTimezone(tz?: string | null) {
  platformTimezone = (tz || 'Asia/Shanghai').trim() || 'Asia/Shanghai'
}

export function getPlatformTimezone() {
  return platformTimezone
}

export function formatLocalDateTime(value?: string | null): string {
  const d = parseApiDate(value)
  if (!d) return '-'
  try {
    return d.toLocaleString('sv-SE', { timeZone: platformTimezone })
  } catch {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    const h = String(d.getHours()).padStart(2, '0')
    const min = String(d.getMinutes()).padStart(2, '0')
    const sec = String(d.getSeconds()).padStart(2, '0')
    return `${y}-${m}-${day} ${h}:${min}:${sec}`
  }
}

export function formatDurationSeconds(totalSec: number): string {
  const sec = Math.max(0, Math.floor(totalSec))
  if (sec < 60) return `${sec} 秒`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min} 分 ${sec % 60} 秒`
  const hour = Math.floor(min / 60)
  return `${hour} 时 ${min % 60} 分`
}

export function calcRunDurationSec(
  run: {
    created_at?: string
    finished_at?: string | null
    elapsed_seconds?: number
    status?: string
  },
  nowMs = Date.now(),
  anchor?: { baseSec: number; atMs: number },
): number | null {
  const finished =
    !!run.finished_at ||
    (run.status && ['success', 'failed', 'rolled_back', 'rejected'].includes(run.status))

  if (typeof run.elapsed_seconds === 'number') {
    if (finished) return run.elapsed_seconds
    if (anchor) {
      return anchor.baseSec + Math.max(0, Math.floor((nowMs - anchor.atMs) / 1000))
    }
    return run.elapsed_seconds
  }

  const start = parseApiDate(run.created_at)
  if (!start) return null
  const end = run.finished_at ? parseApiDate(run.finished_at) : new Date(nowMs)
  if (!end) return null
  return Math.max(0, Math.floor((end.getTime() - start.getTime()) / 1000))
}
