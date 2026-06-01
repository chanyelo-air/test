<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { create as createAsciinemaPlayer } from 'asciinema-player'
import 'asciinema-player/dist/bundle/asciinema-player.css'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'

const props = defineProps<{
  cast: string
  format: string
}>()

const containerRef = ref<HTMLElement | null>(null)
const errorMessage = ref('')
let playerInstance: { dispose?: () => void; addEventListener?: (name: string, cb: () => void) => void } | null = null
let xterm: Terminal | null = null

function cleanup() {
  playerInstance?.dispose?.()
  playerInstance = null
  xterm?.dispose()
  xterm = null
  if (containerRef.value) {
    containerRef.value.innerHTML = ''
  }
}

async function mountPlayer() {
  cleanup()
  errorMessage.value = ''
  await nextTick()
  const el = containerRef.value
  if (!el || !props.cast) return

  if (props.format === 'asciicast') {
    try {
      playerInstance = createAsciinemaPlayer(
        { driver: 'recording', data: props.cast },
        el,
        {
          autoPlay: true,
          preload: true,
          speed: 1,
          fit: 'width',
          terminalFontSize: '14px',
          theme: 'asciinema',
          controls: true,
          pauseOnClick: false,
        },
      ) as typeof playerInstance
      playerInstance?.addEventListener?.('errored', () => {
        errorMessage.value = '录像格式无法解析，请重新连接终端后再试。'
      })
    } catch {
      errorMessage.value = '播放器初始化失败，请刷新页面后重试。'
    }
    return
  }

  // 旧版纯文本录像：静态展示
  xterm = new Terminal({
    fontSize: 14,
    fontFamily: 'Consolas, "Courier New", monospace',
    theme: { background: '#1e1e1e', foreground: '#d4d4d4' },
    disableStdin: true,
    convertEol: true,
  })
  const fit = new FitAddon()
  xterm.loadAddon(fit)
  xterm.open(el)
  fit.fit()
  xterm.write(props.cast)
}

watch(
  () => [props.cast, props.format] as const,
  () => {
    void mountPlayer()
  },
  { immediate: true },
)

onBeforeUnmount(cleanup)
</script>

<template>
  <div class="cast-player-wrap">
    <el-alert
      v-if="errorMessage"
      type="error"
      :closable="false"
      show-icon
      :title="errorMessage"
      style="margin-bottom: 12px"
    />
    <div ref="containerRef" class="cast-player" />
  </div>
</template>

<style scoped>
.cast-player-wrap {
  width: 100%;
}

.cast-player {
  width: 100%;
  min-height: 420px;
  background: #1e1e1e;
  border-radius: 6px;
  overflow: hidden;
}

.cast-player :deep(.ap-player) {
  max-width: 100%;
}
</style>
