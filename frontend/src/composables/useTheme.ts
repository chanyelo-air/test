import { ref, watch } from 'vue'

type Theme = 'light' | 'dark'

const STORAGE_KEY = 'ops-platform-theme'

const current = ref<Theme>((localStorage.getItem(STORAGE_KEY) as Theme) || 'light')

function apply(theme: Theme) {
  document.documentElement.dataset.theme = theme
  localStorage.setItem(STORAGE_KEY, theme)
}

apply(current.value)

watch(current, apply)

export function useTheme() {
  function toggle() {
    current.value = current.value === 'light' ? 'dark' : 'light'
  }

  return { theme: current, toggle }
}
