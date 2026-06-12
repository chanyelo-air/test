/** 平台文字图标：仅允许字母数字，防止 SVG data URI 注入。 */
export function sanitizeLogoAbbr(value: string | null | undefined, maxLen = 4): string {
  const cleaned = (value || '').replace(/[^a-zA-Z0-9]/g, '').slice(0, maxLen)
  return cleaned || 'OP'
}

const BRANDING_LOGO_API_PATH = '/api/v1/system/branding/logo'
const DANGEROUS_PROTOCOL = /^\s*(javascript|data|vbscript|file|blob):/i

/** 与 backend branding_url_safety.sanitize_public_logo_url 一致：仅站内相对路径。 */
export function sanitizeLogoUrl(url: string | null | undefined): string | null {
  const text = (url || '').trim()
  if (!text) return null
  if (DANGEROUS_PROTOCOL.test(text)) return null
  if (/^[a-z][a-z0-9+.-]*:/i.test(text)) return null
  if (text.startsWith(BRANDING_LOGO_API_PATH)) return text
  if (text.startsWith('/') && !text.startsWith('//')) {
    if (text.split('/').includes('..')) return null
    return text
  }
  return null
}

export function resolveLogoUrl(url: string | null | undefined): string | null {
  const safe = sanitizeLogoUrl(url)
  if (!safe || typeof window === 'undefined') return safe
  return `${window.location.origin}${safe}`
}
