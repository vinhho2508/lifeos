import React from 'react'
import { Button, Disclosure } from '@heroui/react'
import {
  BrainCircuit,
  CheckCircle2,
  CircleDashed,
  Loader2,
  Network,
  Wrench,
  XCircle,
} from 'lucide-react'
import { Activity, ToolStep } from '../turn'
import ResultView, { Json } from './ResultView'
import TextBlock from './TextBlock'

const TOOL_LABELS: Record<string, string> = {
  search_documents: 'Searched documents',
  list_documents: 'Listed documents',
  create_task: 'Created task',
  list_tasks: 'Listed tasks',
  update_task: 'Updated task',
  generate_image: 'Generated image',
  fetch_url: 'Read web page',
  create_artifact: 'Created artifact',
  edit_artifact: 'Edited artifact',
  rewrite_artifact: 'Rewrote artifact',
  list_artifacts: 'Listed artifacts',
  read_artifact: 'Read artifact',
  list_scheduled_jobs: 'Listed scheduled jobs',
  run_scheduled_job: 'Ran scheduled job',
  set_scheduled_job_enabled: 'Changed scheduled job',
  delegate_task: 'Subtask',
}

const label = (name: string) => TOOL_LABELS[name] ?? name.replace(/_/g, ' ')

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** An expandable one-line row: the header stays visible, details open below it. */
const Row: React.FC<{
  icon: React.ReactNode
  title: React.ReactNode
  detail?: React.ReactNode
  tone?: 'default' | 'danger'
  children?: React.ReactNode
}> = ({ icon, title, detail, tone = 'default', children }) => {
  const header = (
    <>
      <span className="flex size-4 shrink-0 items-center justify-center">{icon}</span>
      <span className="shrink-0 font-medium text-foreground">{title}</span>
      {detail && (
        <span className={`min-w-0 truncate ${tone === 'danger' ? 'text-danger' : 'text-muted'}`}>
          {detail}
        </span>
      )}
    </>
  )
  if (!children) {
    return <div className="flex items-center gap-2 py-1 text-xs">{header}</div>
  }
  return (
    <Disclosure>
      <Disclosure.Heading>
        <Button
          slot="trigger"
          variant="ghost"
          fullWidth
          className="-mx-1.5 h-auto justify-start gap-2 rounded-md px-1.5 py-1 text-xs font-normal"
        >
          {header}
          <Disclosure.Indicator className="ml-auto size-3.5 shrink-0 text-muted" />
        </Button>
      </Disclosure.Heading>
      <Disclosure.Content>
        <Disclosure.Body className="space-y-2 pb-2 pl-6 pt-1">{children}</Disclosure.Body>
      </Disclosure.Content>
    </Disclosure>
  )
}

const StepRow: React.FC<{ step: ToolStep; isLive: boolean }> = ({ step, isLive }) => {
  const { call, result, substeps, citations } = step
  const isDelegate = call.name === 'delegate_task'

  let icon = <CircleDashed className="size-3.5 text-muted" aria-label="Not finished" />
  if (isLive && !result) icon = <Loader2 className="size-3.5 animate-spin text-muted" aria-label="Running" />
  if (result?.status === 'ok') icon = <CheckCircle2 className="size-3.5 text-success" aria-label="Done" />
  if (result?.status === 'error') icon = <XCircle className="size-3.5 text-danger" aria-label="Failed" />

  let detail = result?.summary ?? (isLive ? 'running…' : 'did not finish')
  if (isDelegate && !result && isLive) {
    const latest = substeps[substeps.length - 1]
    detail = latest ? `${plural(substeps.length, 'step')} · ${label(latest.call.name)}…` : 'starting…'
  }
  const brief = isDelegate && typeof call.input.brief === 'string' ? call.input.brief : null
  const hasInput = Object.keys(call.input).length > 0

  return (
    <Row
      icon={isDelegate && !result ? <Network className="size-3.5 text-muted" /> : icon}
      title={label(call.name)}
      detail={detail}
      tone={result?.status === 'error' ? 'danger' : 'default'}
    >
      {brief && <p className="whitespace-pre-wrap text-xs leading-relaxed text-muted">{brief}</p>}
      {substeps.length > 0 && (
        <div className="border-l border-border pl-3">
          {substeps.map((s) => (
            <StepRow key={s.call.id} step={s} isLive={isLive} />
          ))}
        </div>
      )}
      {result?.status === 'ok' && (
        <ResultView tool={call.name} output={result.output} citations={citations} />
      )}
      {hasInput && !brief && (
        <Row icon={<Wrench className="size-3 text-muted" />} title="Details" detail="input sent to the tool">
          <Json value={call.input} />
        </Row>
      )}
    </Row>
  )
}

const ReasoningRow: React.FC<{ text: string; isLive: boolean }> = ({ text, isLive }) => (
  <Row
    icon={<BrainCircuit className="size-3.5 text-muted" />}
    title={<span className="font-normal text-muted">{isLive ? 'Reasoning…' : 'Reasoning'}</span>}
  >
    <div className="text-xs leading-relaxed text-muted [&_p]:mb-1.5">
      <TextBlock text={text} />
    </div>
  </Row>
)

/** A run of agent activity: narration lines, reasoning and tool steps, in order. */
const ActivityList: React.FC<{ activities: Activity[]; isLive: boolean }> = ({
  activities,
  isLive,
}) => (
  <div className="space-y-0.5">
    {activities.map((a, i) => {
      const last = i === activities.length - 1
      if (a.kind === 'narration') {
        return (
          <p key={a.key} className="py-1 text-sm leading-relaxed text-muted">
            {a.text.trim()}
          </p>
        )
      }
      if (a.kind === 'thinking') return <ReasoningRow key={a.key} text={a.text} isLive={isLive && last} />
      return <StepRow key={a.key} step={a.step} isLive={isLive} />
    })}
  </div>
)

export default ActivityList
