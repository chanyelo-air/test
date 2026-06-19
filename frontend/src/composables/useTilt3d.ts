/** 鼠标跟随 3D 倾斜（卡片/面板） */
export function useTilt3d(maxDeg = 10, liftZ = 12) {
  function onMove(e: MouseEvent) {
    const el = e.currentTarget as HTMLElement | null
    if (!el || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

    const rect = el.getBoundingClientRect()
    const px = (e.clientX - rect.left) / rect.width - 0.5
    const py = (e.clientY - rect.top) / rect.height - 0.5
    const rotateY = px * maxDeg * 2
    const rotateX = -py * maxDeg * 2

    el.style.transform = `rotateX(${rotateX}deg) rotateY(${rotateY}deg) translateZ(${liftZ}px)`
  }

  function onLeave(e: MouseEvent) {
    const el = e.currentTarget as HTMLElement | null
    if (!el) return
    el.style.transform = ''
  }

  return { onMove, onLeave }
}
