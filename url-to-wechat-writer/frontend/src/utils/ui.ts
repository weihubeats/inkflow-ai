import type { TagProps } from 'naive-ui'

export const JOB_STATUS_META: Record<string, { label: string; type: TagProps['type'] }> = {
  queued: { label: '排队中', type: 'default' },
  processing: { label: '生成中', type: 'info' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'error' },
  cancelled: { label: '已取消', type: 'warning' },
}

export function statusMeta(status: string): { label: string; type: TagProps['type'] } {
  return JOB_STATUS_META[status] ?? { label: status, type: 'default' }
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
