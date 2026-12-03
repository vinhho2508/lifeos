import React from 'react'
import { CheckCircle2, Loader2, Network, Wrench, XCircle } from 'lucide-react'
import { ToolCallBlock, ToolResultBlock } from '@/types/chat'
import StepCard from './StepCard'
import TextBlock from './TextBlock'

const TOOL_LABELS: Record<string, string> = {
  search_documents: 'Search documents',
  list_documents: 'List documents',
  create_task: 'Create task',
  list_tasks: 'List tasks',
  update_task: 'Update task',
  generate_image: 'Generate image',
  fetch_url: 'Read web page',
  delegate_task: 'Subtask',
}

export interface ToolStep {
  call: ToolCallBlock
  result?: ToolResultBlock
}

interface ToolStepBlockProps {
  call: ToolCallBlock
  result?: ToolResultBlock
  /** A delegate_task call's subagent steps, in order. */
  substeps?: ToolStep[]
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** One agent tool step: the call and (once it arrives) its result, collapsed by default. */
const ToolStepBlock: React.FC<ToolStepBlockProps> = ({ call, result, substeps = [] }) => {
  const label = TOOL_LABELS[call.name] ?? call.name
  const isDelegate = call.name === 'delegate_task'

  let status = <Loader2 className="size-3.5 animate-spin" aria-label="Running" />
  if (result?.status === 'ok') {
    status = <CheckCircle2 className="size-3.5 text-success" aria-label="Done" />
  }
  if (result?.status === 'error') {
    status = <XCircle className="size-3.5 text-danger" aria-label="Failed" />
  }

  let detail = result ? `· ${result.summary}` : '· running…'
  if (isDelegate && !result) {
    // Live progress while the subagent works: its latest step.
    const latest = substeps[substeps.length - 1]
    detail = latest
      ? `· ${plural(substeps.length, 'step')} · ${TOOL_LABELS[latest.call.name] ?? latest.call.name}…`
      : '· starting…'
  }

  const brief = isDelegate && typeof call.input.brief === 'string' ? call.input.brief : null

  return (
    <StepCard
      icon={isDelegate ? <Network className="size-3.5" /> : <Wrench className="size-3.5" />}
      title={label}
      detail={detail}
      status={status}
    >
      <div>
        <div className="mb-1 text-[11px] font-medium text-muted">{brief ? 'Brief' : 'Input'}</div>
        <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed">
          {brief ?? JSON.stringify(call.input, null, 2)}
        </pre>
      </div>
      {substeps.length > 0 && (
        <div>
          <div className="mb-1 text-[11px] font-medium text-muted">Steps ({substeps.length})</div>
          {substeps.map((step) => (
            <ToolStepBlock key={step.call.id} call={step.call} result={step.result} />
          ))}
        </div>
      )}
      {result && (
        <div>
          <div className="mb-1 text-[11px] font-medium text-muted">
            {isDelegate ? 'Report' : 'Output'}
          </div>
          {isDelegate && typeof result.output === 'string' ? (
            <div className="max-h-96 overflow-auto">
              <TextBlock text={result.output} />
            </div>
          ) : (
            <pre className="max-h-64 overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed">
              {typeof result.output === 'string'
                ? result.output
                : JSON.stringify(result.output, null, 2)}
            </pre>
          )}
        </div>
      )}
    </StepCard>
  )
}

export default ToolStepBlock
