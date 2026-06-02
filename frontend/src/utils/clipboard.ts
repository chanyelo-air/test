import { ElMessage } from 'element-plus'

export async function copyText(text: string, label = '内容'): Promise<boolean> {
  const value = (text ?? '').toString().trim()
  if (!value) {
    ElMessage.warning('没有可复制的内容')
    return false
  }
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
    } else {
      fallbackCopy(value)
    }
    ElMessage.success(`${label}已复制到剪贴板`)
    return true
  } catch {
    try {
      fallbackCopy(value)
      ElMessage.success(`${label}已复制到剪贴板`)
      return true
    } catch {
      ElMessage.error('复制失败，请手动选择后复制')
      return false
    }
  }
}

function fallbackCopy(text: string) {
  const el = document.createElement('textarea')
  el.value = text
  el.style.position = 'fixed'
  el.style.left = '-9999px'
  document.body.appendChild(el)
  el.select()
  document.execCommand('copy')
  document.body.removeChild(el)
}
