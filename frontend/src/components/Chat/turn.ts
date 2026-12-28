/**
 * Assistant turns: applying stream events to content blocks, and laying the blocks out
 * as plan items, activity and the answer (specs/006-execution-visibility).
 */
import {
  CitationBlock,
  ContentBlock,
  ContentDelta,
  PlanItem,
  ToolCallBlock,
  ToolResultBlock,
} from '@/types/chat'

// ---------------------------------------------------------------------------
// Stream → blocks (mirrors TurnRecorder in backend/src/agent/runner.py)
// ---------------------------------------------------------------------------

/** Apply one stream event to the current content blocks. */
export function applyDelta(blocks: ContentBlock[], delta: ContentDelta): ContentBlock[] {
  const next = [...blocks]
  const last = next[next.length - 1]

  switch (delta.type) {
    case 'text': {
      if (last && last.type === 'text') {
        next[next.length - 1] = { ...last, text: last.text + (delta.delta ?? '') }
      } else {
        next.push({ type: 'text', text: delta.delta ?? '' })
      }
      break
    }
    case 'thinking': {
      if (last && last.type === 'thinking' && !last.plan_item_id) {
        next[next.length - 1] = { ...last, thinking: last.thinking + (delta.delta ?? '') }
      } else {
        next.push({ type: 'thinking', thinking: delta.delta ?? '' })
      }
      break
    }
    case 'plan': {
      const plan = { type: 'plan' as const, items: delta.items ?? [] }
      // Always the first block: it renders at the top of the turn.
      if (next[0]?.type === 'plan') next[0] = plan
      else next.unshift(plan)
      break
    }
    case 'segment_end': {
      // The step that just ended called tools: its trailing text was narration, and its
      // text and thinking belong to the plan item it worked on.
      const itemId = delta.plan_item_id
      for (let i = next.length - 1; i >= 0; i--) {
        const block = next[i]
        if (block.type === 'text') {
          next[i] = { type: 'narration', text: block.text, ...(itemId ? { plan_item_id: itemId } : {}) }
        } else if (block.type === 'thinking') {
          next[i] = { ...block, ...(itemId ? { plan_item_id: itemId } : {}) }
        } else {
          break
        }
      }
      break
    }
    case 'image': {
      next.push({ type: 'image', url: delta.url || '', alt: delta.alt })
      break
    }
    case 'citation': {
      next.push({
        type: 'citation',
        document_id: delta.document_id || '',
        chunk_text: delta.chunk_text || '',
        source_name: delta.source_name || 'Document',
        page: delta.page,
        heading_path: delta.heading_path,
        ...(delta.tool_call_id ? { tool_call_id: delta.tool_call_id } : {}),
      })
      break
    }
    case 'tool_call': {
      next.push({
        type: 'tool_call',
        id: delta.id || '',
        name: delta.name || 'tool',
        input: delta.input || {},
        ...(delta.parent_id ? { parent_id: delta.parent_id } : {}),
        ...(delta.plan_item_id ? { plan_item_id: delta.plan_item_id } : {}),
      })
      break
    }
    case 'tool_result': {
      next.push({
        type: 'tool_result',
        id: delta.id || '',
        name: delta.name || 'tool',
        status: delta.status || 'ok',
        summary: delta.summary || '',
        output: delta.output ?? null,
        ...(delta.parent_id ? { parent_id: delta.parent_id } : {}),
        ...(delta.plan_item_id ? { plan_item_id: delta.plan_item_id } : {}),
      })
      break
    }
    case 'artifact': {
      if (!delta.id || !delta.version) break
      next.push({
        type: 'artifact',
        id: delta.id,
        version: delta.version,
        title: delta.title || 'Artifact',
        artifact_type: delta.artifact_type || 'markdown',
        url: delta.url,
        preview: delta.preview,
      })
      break
    }
    case 'error': {
      next.push({ type: 'error', message: delta.message || 'Something went wrong.' })
      break
    }
    default:
      break
  }
  return next
}

/** The answer's plain text (copy button, fallback display). */
export function answerText(blocks: ContentBlock[]): string {
  return blocks
    .filter((b): b is Extract<ContentBlock, { type: 'text' }> => b.type === 'text')
    .map((b) => b.text)
    .join('')
    .trim()
}

// ---------------------------------------------------------------------------
// Blocks → layout
// ---------------------------------------------------------------------------

export interface ToolStep {
  call: ToolCallBlock
  result?: ToolResultBlock
  /** A delegate_task call's subagent steps, in order. */
  substeps: ToolStep[]
  /** Document passages this step found. */
  citations: CitationBlock[]
}

export type Activity =
  | { kind: 'narration'; key: string; text: string }
  | { kind: 'thinking'; key: string; text: string }
  | { kind: 'step'; key: string; step: ToolStep }

/** What the turn delivers to the user: rendered in the answer area. */
export type AnswerBlock = Extract<ContentBlock, { type: 'text' | 'image' | 'artifact' | 'error' }>

export type FlowEntry =
  | { kind: 'activity'; key: string; activities: Activity[] }
  | { kind: 'answer'; key: string; block: AnswerBlock }

export interface TurnLayout {
  plan: PlanItem[] | null
  /** With a plan: the id of the item being worked on (live turns only). */
  activeItemId: string | null
  /** With a plan: each item's activity, in order. */
  itemActivity: Map<string, Activity[]>
  /** With a plan: steps that don't belong to any item. */
  otherActivity: Activity[]
  /**
   * The rest, in arrival order: activity runs and answer blocks. Without a plan this
   * is the whole turn; with one it is the answer (plus reasoning not tied to an item).
   */
  flow: FlowEntry[]
  /** Every document passage the turn found, one per source and page. */
  sources: CitationBlock[]
}

/** "lease.pdf · p.3 · Pets" */
export function citationLabel(c: {
  source_name: string
  page?: number | null
  heading_path?: string | null
}): string {
  return [c.source_name, c.page != null ? `p.${c.page}` : null, c.heading_path]
    .filter(Boolean)
    .join(' · ')
}

function sourceKey(c: CitationBlock): string {
  return `${c.source_name}|${c.page ?? ''}|${c.heading_path ?? ''}`
}

/**
 * Lay out one assistant turn.
 *
 * Stored blocks are already classified (narration vs answer text, plan item stamps).
 * While a turn is live, the latest step's text isn't classified yet: if a plan is still
 * running, it is shown as activity under the active item, where it most likely belongs.
 */
export function buildTurn(blocks: ContentBlock[], isLive: boolean): TurnLayout {
  const plan = blocks.find((b) => b.type === 'plan')
  const items = plan && plan.type === 'plan' ? plan.items : null

  const results = new Map<string, ToolResultBlock>()
  const citationsByCall = new Map<string, CitationBlock[]>()
  const sources = new Map<string, CitationBlock>()
  for (const b of blocks) {
    if (b.type === 'tool_result') results.set(b.id, b)
    if (b.type === 'citation') {
      if (b.tool_call_id) {
        citationsByCall.set(b.tool_call_id, [...(citationsByCall.get(b.tool_call_id) ?? []), b])
      }
      if (!sources.has(sourceKey(b))) sources.set(sourceKey(b), b)
    }
  }
  const stepOf = (call: ToolCallBlock): ToolStep => ({
    call,
    result: results.get(call.id),
    substeps: [],
    citations: citationsByCall.get(call.id) ?? [],
  })
  const steps = new Map<string, ToolStep>()
  for (const b of blocks) {
    if (b.type !== 'tool_call') continue
    const step = stepOf(b)
    steps.set(b.id, step)
    if (b.parent_id) steps.get(b.parent_id)?.substeps.push(step)
  }

  const running = items?.some((i) => i.status !== 'completed') ?? false
  const activeItemId =
    isLive && items && running
      ? (items.find((i) => i.status === 'in_progress') ?? items.find((i) => i.status !== 'completed'))
          ?.id ?? null
      : null

  // Unclassified text/thinking at the end of a live turn (the step in progress).
  let liveFrom = blocks.length
  if (activeItemId) {
    while (liveFrom > 0 && ['text', 'thinking'].includes(blocks[liveFrom - 1].type)) {
      const prev = blocks[liveFrom - 1]
      if (prev.type === 'thinking' && prev.plan_item_id) break
      liveFrom--
    }
  }

  const itemActivity = new Map<string, Activity[]>()
  const otherActivity: Activity[] = []
  const flow: FlowEntry[] = []
  const toFlow = (key: string, activity: Activity) => {
    const tail = flow[flow.length - 1]
    if (tail && tail.kind === 'activity') tail.activities.push(activity)
    else flow.push({ kind: 'activity', key, activities: [activity] })
  }
  const file = (key: string, activity: Activity, itemId: string | undefined) => {
    if (!items) return toFlow(key, activity)
    if (itemId && items.some((i) => i.id === itemId)) {
      itemActivity.set(itemId, [...(itemActivity.get(itemId) ?? []), activity])
    } else if (activity.kind === 'thinking') {
      toFlow(key, activity) // e.g. reasoning before the final answer
    } else {
      otherActivity.push(activity)
    }
  }

  blocks.forEach((b, idx) => {
    const key = `${b.type}-${idx}`
    const live = idx >= liveFrom ? (activeItemId ?? undefined) : undefined
    switch (b.type) {
      case 'narration':
        file(key, { kind: 'narration', key, text: b.text }, b.plan_item_id)
        break
      case 'thinking':
        if (b.thinking.trim()) {
          file(key, { kind: 'thinking', key, text: b.thinking }, b.plan_item_id ?? live)
        }
        break
      case 'tool_call':
        if (!b.parent_id) {
          const step = steps.get(b.id)
          if (step) file(key, { kind: 'step', key, step }, b.plan_item_id)
        }
        break
      case 'text':
        if (live) file(key, { kind: 'narration', key, text: b.text }, live)
        else if (b.text) flow.push({ kind: 'answer', key, block: b })
        break
      case 'image':
      case 'artifact':
      case 'error':
        flow.push({ kind: 'answer', key, block: b })
        break
      default:
        break // plan, tool_result and citation render inside other entries
    }
  })

  return {
    plan: items,
    activeItemId,
    itemActivity,
    otherActivity,
    flow,
    sources: [...sources.values()],
  }
}
