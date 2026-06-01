<script setup lang="ts">
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'

const auth = useAuthStore()
const branding = useBrandingStore()

const patternId = `terminal-wm-${Math.random().toString(36).slice(2, 9)}`

const watermarkText = computed(() => {
  const user = auth.user?.username || auth.user?.display_name || '用户'
  return `${user} · ${branding.name}`
})
</script>

<template>
  <div class="terminal-watermark" aria-hidden="true">
    <svg class="terminal-watermark-svg" xmlns="http://www.w3.org/2000/svg" width="100%" height="100%">
      <defs>
        <pattern
          :id="patternId"
          patternUnits="userSpaceOnUse"
          width="320"
          height="160"
          patternTransform="rotate(-24)"
        >
          <text
            x="8"
            y="88"
            fill="rgba(255, 255, 255, 0.28)"
            font-size="15"
            font-family="Consolas, 'Courier New', monospace"
          >
            {{ watermarkText }}
          </text>
        </pattern>
      </defs>
      <rect width="100%" height="100%" :fill="`url(#${patternId})`" />
    </svg>
  </div>
</template>

<style scoped>
.terminal-watermark {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 9999;
}

.terminal-watermark-svg {
  display: block;
  width: 100%;
  height: 100%;
}
</style>
