import React, { useState } from 'react'
import { ChevronDown, ChevronRight, Pause, Play, Wrench, Zap } from 'lucide-react'
import { Button, Card, Chip, Skeleton } from '@heroui/react'
import { CronJob, CronJobStatus } from '@/services/cronJobsApi'

const statusMeta: Record<
  CronJobStatus,
  { label: string; color: 'default' | 'warning' | 'success' | 'danger' }
> = {
  running: { label: 'Running', color: 'warning' },
  ok: { label: 'OK', color: 'success' },
  error: { label: 'Failed', color: 'danger' },
}

const triggerLabel = { schedule: 'scheduled', ui: 'manual', chat: 'from chat' } as const

function formatTime(iso: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDuration(ms: number | null): string {
  if (ms === null) return ''
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

function lastRun(job: CronJob): string {
  if (!job.last_run_at) return 'Never run'
  const parts = [formatTime(job.last_run_at)]
  if (job.last_trigger) parts.push(triggerLabel[job.last_trigger])
  if (job.last_status !== 'running' && job.last_duration_ms !== null) {
    parts.push(formatDuration(job.last_duration_ms))
  }
  return parts.join(' · ')
}

interface JobListProps {
  jobs: CronJob[] | null
  busy: Set<string>
  onRun: (job: CronJob) => void
  onToggle: (job: CronJob) => void
}

const JobRow: React.FC<{
  job: CronJob
  busy: boolean
  onRun: () => void
  onToggle: () => void
}> = ({ job, busy, onRun, onToggle }) => {
  const [open, setOpen] = useState(false)
  const status = job.running ? 'running' : job.last_status
  const meta = status ? statusMeta[status] : null
  const detail = job.last_error ?? job.last_output
  const Icon = job.internal ? Wrench : Zap

  return (
    <li className="px-4 py-3">
      <div className="flex items-start gap-3">
        <Icon className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-medium">{job.name}</span>
            {!job.enabled && (
              <Chip size="sm" variant="soft" color="default">
                Paused
              </Chip>
            )}
            {meta && (
              <Chip size="sm" variant="soft" color={meta.color}>
                {meta.label}
              </Chip>
            )}
            {job.internal && <span className="text-xs text-muted">internal</span>}
          </div>
          {job.description && <p className="mt-0.5 text-sm text-muted">{job.description}</p>}
          <dl className="mt-1.5 grid grid-cols-1 gap-x-6 gap-y-0.5 text-xs text-muted sm:grid-cols-3">
            <div>
              <dt className="inline">Schedule: </dt>
              <dd className="inline font-mono">{job.cron_expr}</dd>
              <span> ({job.timezone})</span>
            </div>
            <div>
              <dt className="inline">Next: </dt>
              <dd className="inline">{job.enabled ? formatTime(job.next_run_at) : 'paused'}</dd>
            </div>
            <div>
              <dt className="inline">Last: </dt>
              <dd className="inline">{lastRun(job)}</dd>
            </div>
          </dl>
          {detail && (
            <button
              type="button"
              className="mt-1.5 flex items-center gap-1 text-xs font-medium text-muted hover:text-foreground"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
            >
              {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
              {job.last_error ? 'Last error' : 'Last output'}
            </button>
          )}
          {open && detail && (
            <pre
              className={`mt-1.5 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-secondary p-3 text-xs ${
                job.last_error ? 'text-danger' : ''
              }`}
            >
              {detail}
            </pre>
          )}
        </div>
        <div className="flex shrink-0 gap-1">
          <Button
            size="sm"
            variant="ghost"
            aria-label={job.enabled ? 'Pause schedule' : 'Resume schedule'}
            isDisabled={busy}
            onPress={onToggle}
          >
            {job.enabled ? <Pause className="size-4" /> : <Play className="size-4" />}
            <span className="hidden sm:inline">{job.enabled ? 'Pause' : 'Resume'}</span>
          </Button>
          <Button size="sm" variant="secondary" isDisabled={busy || job.running} onPress={onRun}>
            Run now
          </Button>
        </div>
      </div>
    </li>
  )
}

const JobList: React.FC<JobListProps> = ({ jobs, busy, onRun, onToggle }) => {
  if (jobs === null) {
    return (
      <Card className="gap-3">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-14 rounded-lg" />
        ))}
      </Card>
    )
  }
  if (jobs.length === 0) {
    return (
      <Card className="items-center py-8 text-center text-sm text-muted">
        No scheduled jobs are registered.
      </Card>
    )
  }
  return (
    <Card className="gap-0 p-0">
      <ul className="divide-y divide-border">
        {jobs.map((job) => (
          <JobRow
            key={job.name}
            job={job}
            busy={busy.has(job.name)}
            onRun={() => onRun(job)}
            onToggle={() => onToggle(job)}
          />
        ))}
      </ul>
    </Card>
  )
}

export default JobList
