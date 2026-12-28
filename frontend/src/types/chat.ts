export interface TextBlock {
  type: 'text'
  text: string
}

export interface ThinkingBlock {
  type: 'thinking'
  thinking: string
  /** The plan item the step worked on (set once the step's tools are known). */
  plan_item_id?: string
}

/** The one sentence the agent wrote before a batch of tool calls (specs/006). */
export interface NarrationBlock {
  type: 'narration'
  text: string
  plan_item_id?: string
}

export type PlanItemStatus = 'pending' | 'in_progress' | 'completed'

export interface PlanItem {
  id: string
  content: string
  status: PlanItemStatus
}

/** The turn's latest plan; always the first block of a message that has one. */
export interface PlanBlock {
  type: 'plan'
  items: PlanItem[]
}

export interface ImageBlock {
  type: 'image'
  url: string
  alt?: string
}

export interface CitationBlock {
  type: 'citation'
  /** The search step that found it (absent on messages stored before specs/006). */
  tool_call_id?: string
  document_id: string
  chunk_text: string
  source_name: string
  page?: number | null
  heading_path?: string | null
}

export interface ToolCallBlock {
  type: 'tool_call'
  id: string
  name: string
  input: Record<string, unknown>
  /** Set on a subagent's step: the id of the delegate_task call it ran under. */
  parent_id?: string
  plan_item_id?: string
}

export interface ToolResultBlock {
  type: 'tool_result'
  id: string
  name: string
  status: 'ok' | 'error'
  summary: string
  output: unknown
  /** Set on a subagent's step: the id of the delegate_task call it ran under. */
  parent_id?: string
  plan_item_id?: string
}

/** An artifact the agent created or changed; opens the artifact panel (specs/004-artifacts). */
export interface ArtifactBlock {
  type: 'artifact'
  id: string
  version: number
  title: string
  artifact_type: 'markdown' | 'html'
  url?: string
  preview?: string
}

export interface ErrorBlock {
  type: 'error'
  message: string
}

export type ContentBlock =
  | TextBlock
  | ThinkingBlock
  | NarrationBlock
  | PlanBlock
  | ImageBlock
  | CitationBlock
  | ToolCallBlock
  | ToolResultBlock
  | ArtifactBlock
  | ErrorBlock

export interface Message {
  id?: string
  sender: 'USER' | 'ASSISTANT'
  text: string
  content: ContentBlock[]
  timestamp: string
}

/** One NDJSON line from POST /chat/stream (specs/002-agent-loop/contracts/chat-stream.md). */
export interface ContentDelta {
  type: string
  delta?: string
  id?: string
  url?: string
  alt?: string
  document_id?: string
  chunk_text?: string
  source_name?: string
  name?: string
  input?: Record<string, unknown>
  status?: 'ok' | 'error'
  summary?: string
  output?: unknown
  message?: string
  version?: number
  title?: string
  artifact_type?: 'markdown' | 'html'
  preview?: string
  stop_reason?: 'end_turn' | 'max_steps' | 'error' | 'stopped'
  parent_id?: string
  page?: number | null
  heading_path?: string | null
  /** `plan`: the full plan snapshot. */
  items?: PlanItem[]
  /** `segment_end`: what the step's text was (always `narration` for now). */
  kind?: string
  plan_item_id?: string
  /** `citation`: the search step that found it. */
  tool_call_id?: string
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}
