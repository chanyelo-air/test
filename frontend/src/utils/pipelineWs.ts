import type { PipelineRun } from '@/api'

export type PipelineWsMessage = {
  event: 'update'
  data: Partial<PipelineRun> & { id?: number; status?: string; logs?: string }
}

export function parsePipelineWsMessage(raw: string): PipelineWsMessage | null {
  try {
    const msg = JSON.parse(raw) as unknown
    if (!msg || typeof msg !== 'object') return null
    const event = (msg as { event?: unknown }).event
    if (event !== 'update') return null
    const data = (msg as { data?: unknown }).data
    if (!data || typeof data !== 'object') return null
    return { event: 'update', data: data as PipelineWsMessage['data'] }
  } catch {
    return null
  }
}
