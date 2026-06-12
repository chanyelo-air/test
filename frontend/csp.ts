/**
 * Content-Security-Policy — 与 frontend/nginx.conf、backend SecurityHeadersMiddleware 保持一致。
 * 修改此处后请同步 nginx.conf 与 backend/app/middleware/security_headers.py。
 */
export const CONTENT_SECURITY_POLICY =
  "default-src 'self'; " +
  "base-uri 'self'; " +
  "form-action 'self'; " +
  "frame-ancestors 'none'; " +
  "object-src 'none'; " +
  "script-src 'self' 'wasm-unsafe-eval'; " +
  "style-src 'self' 'unsafe-inline'; " +
  "img-src 'self' data: blob:; " +
  "font-src 'self' data:; " +
  "connect-src 'self' ws: wss:; " +
  "worker-src 'self' blob:; " +
  "manifest-src 'self'"

/** Vite 开发/预览：HMR 需 inline/eval script */
export const CONTENT_SECURITY_POLICY_DEV = CONTENT_SECURITY_POLICY.replace(
  "script-src 'self' 'wasm-unsafe-eval'",
  "script-src 'self' 'wasm-unsafe-eval' 'unsafe-inline' 'unsafe-eval'",
)

export const SECURITY_RESPONSE_HEADERS: Record<string, string> = {
  'Content-Security-Policy': CONTENT_SECURITY_POLICY,
  'X-Frame-Options': 'DENY',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'X-XSS-Protection': '1; mode=block',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=()',
}

export const SECURITY_RESPONSE_HEADERS_DEV: Record<string, string> = {
  ...SECURITY_RESPONSE_HEADERS,
  'Content-Security-Policy': CONTENT_SECURITY_POLICY_DEV,
}
