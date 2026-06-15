import { defineStore } from 'pinia'
import { settingsApi, type PlatformBranding } from '@/api'
import { setPlatformTimezone } from '@/utils/datetime'
import { sanitizeLogoAbbr, resolveLogoUrl, sanitizeLogoUrl } from '@/utils/brandingText'

const DEFAULTS: PlatformBranding = {
  name: 'OpsPlatform',
  subtitle: '运维平台',
  tagline: '企业级轻量容器云运维平台',
  copyright_text: '',
  logo_abbr: 'OP',
  logo_url: null,
  timezone: 'Asia/Shanghai',
  terminal_watermark_enabled: false,
  sftp_max_upload_mb: 8192,
  sftp_max_read_kb: 512,
  platform_logo_max_mb: 2,
  http_max_body_mb: 64,
}

export const useBrandingStore = defineStore('branding', {
  state: (): PlatformBranding & { loaded: boolean; fetchOk: boolean } => ({
    ...DEFAULTS,
    loaded: false,
    fetchOk: false,
  }),
  getters: {
    safeLogoUrl(state): string | null {
      return sanitizeLogoUrl(state.logo_url)
    },
  },
  actions: {
    apply(payload: PlatformBranding) {
      this.name = payload.name || DEFAULTS.name
      this.subtitle = payload.subtitle || DEFAULTS.subtitle
      this.tagline = payload.tagline || DEFAULTS.tagline
      this.copyright_text = payload.copyright_text || ''
      this.logo_abbr = sanitizeLogoAbbr(payload.logo_abbr || DEFAULTS.logo_abbr)
      this.logo_url = sanitizeLogoUrl(payload.logo_url)
      this.timezone = payload.timezone || DEFAULTS.timezone
      setPlatformTimezone(this.timezone)
      this.terminal_watermark_enabled =
        payload.terminal_watermark_enabled === true || payload.terminal_watermark_enabled === 'true'
      this.sftp_max_upload_mb = Number(payload.sftp_max_upload_mb) || DEFAULTS.sftp_max_upload_mb!
      this.sftp_max_read_kb = Number(payload.sftp_max_read_kb) || DEFAULTS.sftp_max_read_kb!
      this.platform_logo_max_mb = Number(payload.platform_logo_max_mb) || DEFAULTS.platform_logo_max_mb!
      this.http_max_body_mb = Number(payload.http_max_body_mb) || DEFAULTS.http_max_body_mb!
      this.applyFavicon()
    },
    applyFavicon() {
      let href: string
      const logoHref = resolveLogoUrl(this.logo_url)
      if (logoHref) {
        href = logoHref
      } else {
        const abbr = sanitizeLogoAbbr(this.logo_abbr, 2)
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#2563eb"/><text x="16" y="21" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700" font-family="Inter,Arial,sans-serif">${abbr}</text></svg>`
        href = `data:image/svg+xml,${encodeURIComponent(svg)}`
      }
      const links = ['icon', 'shortcut icon']
      for (const rel of links) {
        let link = document.querySelector(`link[rel="${rel}"]`) as HTMLLinkElement | null
        if (!link) {
          link = document.createElement('link')
          link.rel = rel
          document.head.appendChild(link)
        }
        link.type = href.startsWith('data:image/svg') ? 'image/svg+xml' : ''
        link.href = href
      }
    },
    applyDocumentTitle(pageTitle?: string) {
      document.title = pageTitle ? `${pageTitle} · ${this.name}` : this.name
    },
    async load() {
      try {
        const { data } = await settingsApi.getBranding()
        this.apply(data)
        this.fetchOk = true
      } catch (err) {
        console.warn('[branding] 加载平台配置失败，使用默认值', err)
        if (!this.fetchOk) this.apply(DEFAULTS)
      } finally {
        this.loaded = true
        this.applyDocumentTitle()
      }
    },
  },
})
