import React, { useCallback, useEffect, useState } from 'react'
import { toast } from '@heroui/react'
import Page from '@/components/Layout/Page'
import JobList from '@/components/ScheduledJobs/JobList'
import { CronJob, listCronJobs, runCronJob, setCronJobEnabled } from '@/services/cronJobsApi'
import { errorDetail } from '@/services/documentsApi'

const POLL_MS = 2000

const ScheduledJobsPage: React.FC = () => {
  const [jobs, setJobs] = useState<CronJob[] | null>(null)
  const [busy, setBusy] = useState<Set<string>>(new Set())

  const load = useCallback(async () => {
    try {
      setJobs(await listCronJobs())
    } catch (err) {
      console.error('Failed to load scheduled jobs', err)
      setJobs((current) => current ?? [])
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // Poll while any job is running so its result shows up without a reload.
  const running = jobs?.some((j) => j.running) ?? false
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(load, POLL_MS)
    return () => window.clearInterval(timer)
  }, [running, load])

  const replace = (job: CronJob) =>
    setJobs((list) => (list ?? []).map((j) => (j.name === job.name ? job : j)))

  const withBusy = async (name: string, action: () => Promise<void>) => {
    setBusy((s) => new Set(s).add(name))
    try {
      await action()
    } finally {
      setBusy((s) => {
        const next = new Set(s)
        next.delete(name)
        return next
      })
    }
  }

  const handleRun = (job: CronJob) =>
    withBusy(job.name, async () => {
      try {
        replace(await runCronJob(job.name))
        toast.success('Started', { description: job.name })
      } catch (err) {
        toast.danger('Could not run job', { description: errorDetail(err, 'Please try again.') })
      }
    })

  const handleToggle = (job: CronJob) =>
    withBusy(job.name, async () => {
      if (
        job.enabled &&
        job.internal &&
        !window.confirm(`"${job.name}" is a maintenance job. Pause it anyway?`)
      ) {
        return
      }
      try {
        replace(await setCronJobEnabled(job.name, !job.enabled))
      } catch (err) {
        toast.danger('Could not update job', { description: errorDetail(err, 'Please try again.') })
      }
    })

  return (
    <Page
      title="Scheduled jobs"
      description="Jobs run on their schedule and DM you on Slack. Schedules are defined in code."
      width="max-w-5xl"
    >
      <JobList jobs={jobs} busy={busy} onRun={handleRun} onToggle={handleToggle} />
    </Page>
  )
}

export default ScheduledJobsPage
