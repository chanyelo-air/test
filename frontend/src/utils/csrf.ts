const CSRF_COOKIE = 'ops_csrf_token='

export function readCsrfCookie(): string | null {
  if (typeof document === 'undefined') return null
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(CSRF_COOKIE)) {
      return decodeURIComponent(trimmed.slice(CSRF_COOKIE.length))
    }
  }
  return null
}

let inflight: Promise<void> | null = null

/** 若 Cookie 中尚无 CSRF，则调用 fetcher（通常为 GET /auth/csrf）获取。 */
export async function ensureCsrfToken(fetcher: () => Promise<unknown>): Promise<void> {
  if (readCsrfCookie()) return
  if (!inflight) {
    inflight = fetcher()
      .then(() => undefined)
      .finally(() => {
        inflight = null
      })
  }
  await inflight
}

export const CSRF_HEADER = 'X-CSRF-Token'
export const WS_CSRF_QUERY = 'csrf_token'

/** WebSocket 无法带自定义头，将 CSRF token 附加到 URL query（双提交 Cookie）。 */
export function appendCsrfQuery(url: string): string {
  const csrf = readCsrfCookie()
  if (!csrf) return url
  const sep = url.includes('?') ? '&' : '?'
  return `${url}${sep}${WS_CSRF_QUERY}=${encodeURIComponent(csrf)}`
}

const UNSAFE_METHODS = new Set(['post', 'put', 'patch', 'delete'])

export function isUnsafeMethod(method: string | undefined): boolean {
  return UNSAFE_METHODS.has((method || 'get').toLowerCase())
}
