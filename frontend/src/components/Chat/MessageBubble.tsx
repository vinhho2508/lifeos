import React from 'react'
import { Alert, Chip } from '@heroui/react'
import { ContentBlock, Message, ToolCallBlock, ToolResultBlock } from '@/types/chat'
import TextBlock from './ContentBlocks/TextBlock'
import ThinkingBlock from './ContentBlocks/ThinkingBlock'
import ImageBlock from './ContentBlocks/ImageBlock'
import ToolStepBlock from './ContentBlocks/ToolStepBlock'
import ArtifactCard from './ContentBlocks/ArtifactCard'
import ThinkingAnimation from './ThinkingAnimation'

interface MessageBubbleProps {
  message: Message
  isStreaming?: boolean
  isLast?: boolean
}

interface ContentBlockRendererProps {
  block: ContentBlock
  isStreaming?: boolean
  results: Map<string, ToolResultBlock>
  /** Subagent steps, by the id of the delegate_task call they ran under. */
  substeps: Map<string, ToolCallBlock[]>
}

const ContentBlockRenderer: React.FC<ContentBlockRendererProps> = ({
  block,
  isStreaming,
  results,
  substeps,
}) => {
  // A subagent's step renders inside its delegate_task card, not on its own.
  if ((block.type === 'tool_call' || block.type === 'tool_result') && block.parent_id) {
    return null
  }
  switch (block.type) {
    case 'text':
      return <TextBlock text={block.text} />
    case 'thinking':
      return <ThinkingBlock thinking={block.thinking} isStreaming={isStreaming} />
    case 'image':
      return <ImageBlock url={block.url} alt={block.alt} />
    case 'citation':
      return (
        <Chip size="sm" color="accent" variant="soft" className="my-1">
          Source: {block.source_name}
          {block.page != null && ` · p.${block.page}`}
          {block.heading_path && ` · ${block.heading_path}`}
        </Chip>
      )
    case 'tool_call':
      return (
        <ToolStepBlock
          call={block}
          result={results.get(block.id)}
          substeps={(substeps.get(block.id) ?? []).map((call) => ({
            call,
            result: results.get(call.id),
          }))}
        />
      )
    case 'tool_result':
      // Rendered inside the card of its tool_call.
      return null
    case 'artifact':
      return <ArtifactCard block={block} />
    case 'error':
      return (
        <Alert status="danger" className="my-1">
          <Alert.Content>
            <Alert.Description>{block.message}</Alert.Description>
          </Alert.Content>
        </Alert>
      )
    default:
      return null
  }
}

const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  isStreaming = false,
  isLast = false,
}) => {
  const isUser = message.sender === 'USER'

  // Show thinking animation inside the assistant bubble when:
  // - it's the last message
  // - we're streaming
  // - the bubble has zero content blocks
  const showBubbleAnimation = !isUser && isLast && isStreaming && message.content.length === 0

  // Tool results render inside the card of the tool_call with the same id, and a
  // subagent's steps inside the card of the delegate_task call they ran under.
  const results = new Map<string, ToolResultBlock>()
  const substeps = new Map<string, ToolCallBlock[]>()
  for (const block of message.content ?? []) {
    if (block.type === 'tool_result') results.set(block.id, block)
    if (block.type === 'tool_call' && block.parent_id) {
      substeps.set(block.parent_id, [...(substeps.get(block.parent_id) ?? []), block])
    }
  }

  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={
          isUser
            ? // Links default to the accent colour, which would vanish on the accent bubble.
              'max-w-[85%] break-words rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-sm text-accent-foreground [&_a]:text-current'
            : 'w-full min-w-0 text-sm leading-relaxed text-foreground'
        }
      >
        {message.content && message.content.length > 0 ? (
          message.content.map((block, idx) => (
            <ContentBlockRenderer
              key={idx}
              block={block}
              isStreaming={isStreaming}
              results={results}
              substeps={substeps}
            />
          ))
        ) : showBubbleAnimation ? (
          <ThinkingAnimation size="sm" />
        ) : (
          <span className="whitespace-pre-wrap">{message.text}</span>
        )}
      </div>
    </div>
  )
}

export default MessageBubble
