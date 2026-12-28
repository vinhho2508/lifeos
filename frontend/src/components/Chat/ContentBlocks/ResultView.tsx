import React from 'react'
import { Chip } from '@heroui/react'
import { format, isValid, parseISO } from 'date-fns'
import { CalendarClock, ExternalLink, FileText, Timer } from 'lucide-react'
import { CitationBlock } from '@/types/chat'
import { citationLabel } from '../turn'
import TextBlock from './TextBlock'

/** A typed, readable view of one tool's output (specs/006 D4), JSON as the fallback. */

type Row = Record<string, unknown>

const isRow = (v: unknown): v is Row => !!v && typeof v === 'object' && !Array.isArray(v)
const rows = (v: unknown): Row[] | null => (Array.isArray(v) && v.every(isRow) ? v : null)
const str = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined)

function when(value: unknown): string | undefined {
  const s = str(value)
  if (!s) return undefined
  const date = parseISO(s)
  return isValid(date) ? format(date, 'EEE d MMM, HH:mm') : s
}

const TASK_STATUS: Record<string, { label: string; color: 'default' | 'accent' | 'success' }> = {
  TODO: { label: 'To do', color: 'default' },
  WORKING: { label: 'In progress', color: 'accent' },
  DONE: { label: 'Done', color: 'success' },
}

const TaskRows: React.FC<{ tasks: Row[] }> = ({ tasks }) => (
  <ul className="divide-y divide-border rounded-lg border border-border">
    {tasks.map((t, i) => {
      const status = TASK_STATUS[String(t.status)] ?? { label: String(t.status), color: 'default' }
      return (
        <li key={String(t.id ?? i)} className="flex items-center gap-2 px-3 py-2">
          <Chip size="sm" variant="soft" color={status.color} className="shrink-0">
            {status.label}
          </Chip>
          <span className="min-w-0 flex-1 truncate text-foreground">{String(t.title ?? '')}</span>
          {when(t.due_date) && (
            <span className="flex shrink-0 items-center gap-1 text-xs text-muted">
              <CalendarClock className="size-3" />
              {when(t.due_date)}
            </span>
          )}
        </li>
      )
    })}
  </ul>
)

const Passages: React.FC<{ hits: Row[] }> = ({ hits }) => (
  <ul className="space-y-2">
    {hits.map((h, i) => (
      <li key={i} className="rounded-lg border border-border px-3 py-2">
        <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-foreground">
          <FileText className="size-3 shrink-0 text-muted" />
          <span className="truncate">
            {citationLabel({
              source_name: String(h.source_name ?? 'Document'),
              page: typeof h.page === 'number' ? h.page : null,
              heading_path: str(h.heading_path),
            })}
          </span>
        </div>
        <p className="line-clamp-3 text-xs leading-relaxed text-muted">{String(h.chunk_text ?? '')}</p>
      </li>
    ))}
  </ul>
)

const Documents: React.FC<{ docs: Row[] }> = ({ docs }) => (
  <ul className="divide-y divide-border rounded-lg border border-border">
    {docs.map((d, i) => (
      <li key={String(d.id ?? i)} className="flex items-center gap-2 px-3 py-2">
        <FileText className="size-3.5 shrink-0 text-muted" />
        <span className="min-w-0 flex-1 truncate text-foreground">{String(d.name ?? '')}</span>
        <span className="shrink-0 text-xs text-muted">
          {String(d.status ?? '').toLowerCase()}
          {typeof d.chunks === 'number' ? ` · ${d.chunks} chunks` : ''}
        </span>
      </li>
    ))}
  </ul>
)

const Jobs: React.FC<{ jobs: Row[] }> = ({ jobs }) => (
  <ul className="divide-y divide-border rounded-lg border border-border">
    {jobs.map((j, i) => (
      <li key={String(j.name ?? i)} className="px-3 py-2">
        <div className="flex items-center gap-2">
          <Timer className="size-3.5 shrink-0 text-muted" />
          <span className="min-w-0 flex-1 truncate font-medium text-foreground">
            {String(j.name ?? '')}
          </span>
          <Chip size="sm" variant="soft" color={j.enabled ? 'success' : 'default'}>
            {j.enabled ? 'On' : 'Paused'}
          </Chip>
        </div>
        <div className="mt-0.5 pl-5.5 text-xs text-muted">
          {[str(j.schedule), when(j.last_run) && `last run ${when(j.last_run)}`, str(j.last_status)]
            .filter(Boolean)
            .join(' · ')}
        </div>
      </li>
    ))}
  </ul>
)

/** Flat object as label/value rows; nested values fall back to JSON. */
const Fields: React.FC<{ data: Row }> = ({ data }) => (
  <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-xs">
    {Object.entries(data).map(([k, v]) => (
      <React.Fragment key={k}>
        <dt className="text-muted">{k.replace(/_/g, ' ')}</dt>
        <dd className="min-w-0 break-words font-mono text-foreground">
          {typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v)}
        </dd>
      </React.Fragment>
    ))}
  </dl>
)

export const Json: React.FC<{ value: unknown }> = ({ value }) => (
  <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-lg bg-surface-secondary p-2 font-mono text-xs leading-relaxed">
    {typeof value === 'string' ? value : JSON.stringify(value, null, 2)}
  </pre>
)

interface ResultViewProps {
  tool: string
  output: unknown
  citations?: CitationBlock[]
}

const ResultView: React.FC<ResultViewProps> = ({ tool, output, citations = [] }) => {
  const list = rows(output)

  if (tool === 'search_documents') {
    const hits = list ?? (citations as unknown as Row[])
    return hits.length ? <Passages hits={hits} /> : <p className="text-xs text-muted">No passages matched.</p>
  }
  if (tool === 'list_tasks' && list) {
    return list.length ? <TaskRows tasks={list} /> : <p className="text-xs text-muted">No tasks.</p>
  }
  if ((tool === 'create_task' || tool === 'update_task') && isRow(output)) {
    return <TaskRows tasks={[output]} />
  }
  if (tool === 'list_documents' && list) {
    return list.length ? <Documents docs={list} /> : <p className="text-xs text-muted">No documents.</p>
  }
  if (tool === 'list_scheduled_jobs' && list) return <Jobs jobs={list} />
  if (tool === 'set_scheduled_job_enabled' && isRow(output)) return <Jobs jobs={[output]} />
  if (tool === 'run_scheduled_job' && isRow(output) && str(output.text)) {
    return (
      <div className="max-h-80 overflow-auto text-sm">
        <TextBlock text={String(output.text)} />
      </div>
    )
  }
  if (tool === 'fetch_url' && isRow(output) && str(output.url)) {
    return (
      <a
        href={String(output.url)}
        target="_blank"
        rel="noreferrer"
        className="flex items-center gap-1.5 text-xs text-link hover:underline"
      >
        <ExternalLink className="size-3 shrink-0" />
        <span className="truncate">{str(output.title) ?? String(output.url)}</span>
        {typeof output.chars === 'number' && (
          <span className="shrink-0 text-muted">· {output.chars.toLocaleString()} chars</span>
        )}
      </a>
    )
  }
  if (tool === 'delegate_task' && typeof output === 'string') {
    return (
      <div className="max-h-96 overflow-auto text-sm">
        <TextBlock text={output} />
      </div>
    )
  }
  if (output == null) return null
  if (isRow(output) && Object.values(output).every((v) => typeof v !== 'object' || v === null)) {
    return <Fields data={output} />
  }
  return <Json value={output} />
}

export default ResultView
