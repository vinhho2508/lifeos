import React, { useMemo, useState } from 'react'
import { Alert, Button, Tooltip } from '@heroui/react'
import { Check, Copy, FileText } from 'lucide-react'
import { CitationBlock, Message } from '@/types/chat'
import TextBlock from './ContentBlocks/TextBlock'
import ImageBlock from './ContentBlocks/ImageBlock'
import ArtifactCard from './ContentBlocks/ArtifactCard'
import ActivityList from './ContentBlocks/Activity'
import PlanView from './ContentBlocks/PlanView'
import ThinkingAnimation from './ThinkingAnimation'
import { AnswerBlock, answerText, buildTurn, citationLabel } from './turn'

interface MessageBubbleProps {
  message: Message
  /** This message is the assistant turn being streamed right now. */
  isLive?: boolean
}

const Answer: React.FC<{ block: AnswerBlock }> = ({ block }) => {
  switch (block.type) {
    case 'text':
      return <TextBlock text={block.text} />
    case 'image':
      return <ImageBlock url={block.url} alt={block.alt} />
    case 'artifact':
      return <ArtifactCard block={block} />
    case 'error':
      return (
        <Alert status="danger" className="my-2">
          <Alert.Content>
            <Alert.Description>{block.message}</Alert.Description>
          </Alert.Content>
        </Alert>
      )
  }
}

const Sources: React.FC<{ sources: CitationBlock[] }> = ({ sources }) => (
  <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs">
    <span className="text-muted">Sources</span>
    {sources.map((c) => (
      <span
        key={citationLabel(c)}
        title={c.chunk_text}
        className="inline-flex max-w-full items-center gap-1 rounded-md border border-border bg-surface-secondary px-1.5 py-0.5 text-foreground"
      >
        <FileText className="size-3 shrink-0 text-muted" />
        <span className="truncate">{citationLabel(c)}</span>
      </span>
    ))}
  </div>
)

const CopyButton: React.FC<{ text: string }> = ({ text }) => {
  const [copied, setCopied] = useState(false)
  return (
    <Tooltip delay={300}>
      <Button
        isIconOnly
        size="sm"
        variant="ghost"
        aria-label="Copy reply"
        className="size-7 min-w-7 text-muted"
        onPress={async () => {
          await navigator.clipboard.writeText(text)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        }}
      >
        {copied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
      </Button>
      <Tooltip.Content>{copied ? 'Copied' : 'Copy'}</Tooltip.Content>
    </Tooltip>
  )
}

/** One assistant turn: plan (if any) with its steps, then the answer and its sources. */
const AssistantTurn: React.FC<{ message: Message; isLive: boolean }> = ({ message, isLive }) => {
  const layout = useMemo(() => buildTurn(message.content ?? [], isLive), [message.content, isLive])
  const copyText = answerText(message.content ?? []) || message.text

  if (!message.content?.length) {
    return isLive ? <ThinkingAnimation size="sm" text="Working" /> : (
      <span className="whitespace-pre-wrap">{message.text}</span>
    )
  }

  return (
    <div className="group/turn">
      {layout.plan && (
        <PlanView
          items={layout.plan}
          itemActivity={layout.itemActivity}
          otherActivity={layout.otherActivity}
          activeItemId={layout.activeItemId}
          isLive={isLive}
        />
      )}
      {layout.flow.map((entry, i) =>
        entry.kind === 'activity' ? (
          <div key={entry.key} className="my-1.5">
            <ActivityList
              activities={entry.activities}
              isLive={isLive && i === layout.flow.length - 1}
            />
          </div>
        ) : (
          <Answer key={entry.key} block={entry.block} />
        ),
      )}
      {isLive && layout.flow[layout.flow.length - 1]?.kind !== 'answer' && !layout.activeItemId && (
        <ThinkingAnimation size="sm" text="Working" />
      )}
      {layout.sources.length > 0 && <Sources sources={layout.sources} />}
      {!isLive && copyText && (
        <div className="mt-1 flex opacity-0 transition-opacity focus-within:opacity-100 group-hover/turn:opacity-100">
          <CopyButton text={copyText} />
        </div>
      )}
    </div>
  )
}

const MessageBubble: React.FC<MessageBubbleProps> = ({ message, isLive = false }) => {
  if (message.sender === 'USER') {
    return (
      <div className="flex justify-end">
        {/* Links default to the accent colour, which would vanish on the accent bubble. */}
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-sm text-accent-foreground [&_a]:text-current">
          {message.text}
        </div>
      </div>
    )
  }
  return (
    <div className="w-full min-w-0 text-[15px] leading-7 text-foreground">
      <AssistantTurn message={message} isLive={isLive} />
    </div>
  )
}

export default MessageBubble
