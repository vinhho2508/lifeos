export interface TextBlock {
  type: 'text'
  text: string
}

export interface ThinkingBlock {
  type: 'thinking'
  thinking: string
}

export interface ImageBlock {
  type: 'image'
  url: string
  alt?: string
}

export interface CitationBlock {
  type: 'citation'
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
  stop_reason?: 'end_turn' | 'max_steps' | 'error'
  parent_id?: string
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}
