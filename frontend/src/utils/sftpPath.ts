/** 远程 POSIX 路径校验，与 backend/app/services/sftp_service.py 保持一致。 */

export class SftpPathError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'SftpPathError'
  }
}

export function safeRemoteName(name: string): string {
  const normalized = (name || '').replace(/\\/g, '/')
  const segments = normalized.split('/').filter(Boolean)
  const base = segments.length ? segments[segments.length - 1]! : ''
  if (!base || base === '.' || base === '..') {
    throw new SftpPathError('非法文件名')
  }
  if (base.includes('\0')) {
    throw new SftpPathError('非法文件名')
  }
  return base
}

export function normalizeRemotePath(path: string): string {
  let raw = (path || '/').replace(/\\/g, '/').trim()
  if (!raw || raw === '.') return '/'
  if (!raw.startsWith('/')) raw = `/${raw}`

  const parts: string[] = []
  for (const segment of raw.split('/')) {
    if (!segment || segment === '.') continue
    if (segment === '..') {
      if (parts.length) parts.pop()
      else throw new SftpPathError('非法路径')
      continue
    }
    parts.push(segment)
  }

  const normalized = parts.length ? `/${parts.join('/')}` : '/'
  if (normalized === '/..' || normalized.includes('/../') || normalized.endsWith('/..')) {
    throw new SftpPathError('非法路径')
  }
  return normalized
}

export function joinRemotePath(base: string, name: string): string {
  const safeName = safeRemoteName(name)
  const baseNorm = normalizeRemotePath(base)
  if (baseNorm === '/') return normalizeRemotePath(`/${safeName}`)
  return normalizeRemotePath(`${baseNorm}/${safeName}`)
}

export function assertSafeRemotePath(path: string): string {
  return normalizeRemotePath(path)
}

export function isSftpPathError(err: unknown): err is SftpPathError {
  return err instanceof SftpPathError
}
