/**
 * 启动 MutationObserver 拦截 asciinema-player（及其他第三方库）
 * 动态注入的 Google Fonts <link>/<style>，确保 CSP font-src 'self' 策略一致性。
 *
 * 该 Observer 在整个应用生命周期内保持活跃，不主动断开。
 */
export function blockGoogleFonts(): void {
  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      for (const node of m.addedNodes) {
        // 拦截 <link rel="stylesheet" href="https://fonts.googleapis.com/...">
        if (node instanceof HTMLLinkElement && node.href.includes('fonts.googleapis.com')) {
          node.remove()
        }
        // 拦截 <style> 中的 @import url("https://fonts.googleapis.com/...")
        if (
          node instanceof HTMLStyleElement &&
          node.textContent?.includes('fonts.googleapis.com')
        ) {
          node.remove()
        }
      }
    }
  })

  // 启动时先清理已存在的 Google Fonts 节点（处理热更新 / 动态导入场景）
  document.head.querySelectorAll('link[href*="fonts.googleapis.com"]').forEach((el) => el.remove())
  document.head.querySelectorAll('style').forEach((el) => {
    if (el.textContent?.includes('fonts.googleapis.com')) el.remove()
  })

  observer.observe(document.head, { childList: true })
}
