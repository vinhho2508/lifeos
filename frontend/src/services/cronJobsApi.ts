import api from './api'

export type CronJobStatus = 'running' | 'ok' | 'error'
export type CronJobTrigger = 'schedule' | 'ui' | 'chat'

export interface CronJob {
  name: string
  description: string
  cron_expr: string
  timezone: string
  internal: boolean
  enabled: boolean
  running: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_status: CronJobStatus | null
  last_duration_ms: number | null
  last_error: string | null
  last_output: string | null
  last_trigger: CronJobTrigger | null
}

export async function listCronJobs(): Promise<CronJob[]> {
  const { data } = await api.get('/cron-jobs/')
  return data
}

/** Starts the job in the background; poll listCronJobs for the result. */
export async function runCronJob(name: string): Promise<CronJob> {
  const { data } = await api.post(`/cron-jobs/${encodeURIComponent(name)}/run`)
  return data
}

export async function setCronJobEnabled(name: string, enabled: boolean): Promise<CronJob> {
  const { data } = await api.patch(`/cron-jobs/${encodeURIComponent(name)}`, { enabled })
  return data
}
