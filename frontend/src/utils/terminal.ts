import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { appendCsrfQuery } from '@/utils/csrf'

export interface TerminalHost {
  id: number
  node_id?: number
  name: string
  hostname: string
  port: number
  host_type: string
  jump_host_name?: string
  has_credential?: boolean
}

/** WebSocket：HttpOnly Cookie 鉴权 + query csrf_token 双提交 */
export function terminalWsUrl(hostId: number): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const base = `${proto}//${window.location.host}/api/v1/terminal/ws/${hostId}`
  return appendCsrfQuery(base)
}

export class TerminalSession {
  term: Terminal
  fitAddon: FitAddon
  ws: WebSocket | null = null
  host: TerminalHost
  private gotMessage = false
  onBlocked?: (msg: string) => void
  onClosed?: () => void
  private resizeHandler?: () => void

  constructor(host: TerminalHost, container: HTMLElement) {
    this.host = host
    this.term = new Terminal({
      cursorBlink: true,
      fontSize: 14,
      fontFamily: 'Consolas, "Courier New", monospace',
      theme: { background: '#1e1e1e', foreground: '#d4d4d4' },
      convertEol: true,
    })
    this.fitAddon = new FitAddon()
    this.term.loadAddon(this.fitAddon)
    this.term.open(container)
    this.fitTerminal()
  }

  private isContainerVisible(): boolean {
    const el = this.term.element?.parentElement
    if (!el) return false
    return el.clientWidth > 0 && el.clientHeight > 0
  }

  fitTerminal() {
    if (!this.isContainerVisible()) return false
    try {
      this.fitAddon.fit()
      if (this.term.cols > 0 && this.term.rows > 0) {
        this.term.refresh(0, this.term.rows - 1)
      }
      return true
    } catch {
      /* container may be hidden during tab transition */
      return false
    }
  }

  connect() {
    this.term.write('WebSocket connecting ... ')
    const url = terminalWsUrl(this.host.id)
    this.ws = new WebSocket(url)

    this.ws.onopen = () => {
      this.term.write('ok\r\n')
      this.term.focus()
      this.sendResize()
    }

    // Spug 协议: 服务端直接推送纯文本
    this.ws.onmessage = (ev) => {
      this.gotMessage = true
      this.term.write(ev.data)
    }

    this.ws.onerror = () => {
      if (!this.gotMessage) {
        this.term.write('\r\n\r\n\x1b[31mWebSocket 连接异常，请稍后重试\x1b[0m\r\n')
      }
    }

    this.ws.onclose = () => {
      setTimeout(() => {
        this.term.write('\r\n\r\n\x1b[31mConnection is closed.\x1b[0m\r\n')
      }, 200)
      this.onClosed?.()
    }

    // Spug 协议: {"data": "..."}
    this.term.onData((data) => {
      if (this.ws?.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({ data }))
      }
    })

    this.term.onResize(({ cols, rows }) => {
      if (!this.isContainerVisible()) return
      if (this.ws?.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({ resize: [cols, rows] }))
      }
    })

    this.resizeHandler = () => {
      if (this.isContainerVisible()) this.sendResize()
    }
    window.addEventListener('resize', this.resizeHandler)
  }

  sendResize() {
    const apply = () => {
      if (!this.fitTerminal()) return
      if (this.ws?.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({ resize: [this.term.cols, this.term.rows] }))
      }
    }
    requestAnimationFrame(() => {
      requestAnimationFrame(apply)
    })
  }

  focus() {
    this.term.focus()
  }

  dispose() {
    if (this.resizeHandler) {
      window.removeEventListener('resize', this.resizeHandler)
    }
    this.ws?.close()
    this.ws = null
    this.term.dispose()
  }
}
