import React, { useState, useEffect, useRef, useCallback } from 'react'
import { ArrowUp, Sparkles, Square } from 'lucide-react'
import { Button, TextArea } from '@heroui/react'
import { Message, ContentDelta } from '@/types/chat'
import { syncBrowserTimezone } from '@/services/settingsApi'
import { handleUnauthorized } from '@/services/api'
import { createConversation, getConversationMessages, stopRun } from '@/services/chatApi'
import MessageBubble from './MessageBubble'
import ThinkingAnimation from './ThinkingAnimation'
import { answerText, applyDelta } from './turn'

/** The reading column: chat text past ~720px gets hard to follow. */
const COLUMN = 'mx-auto w-full max-w-[720px]'

const SUGGESTIONS = [
  'What is on my task board?',
  'Add a task: review the weekly plan',
  'Summarize my uploaded documents',
]

interface ChatProps {
  /** Conversation to show; undefined for a new chat (created on first send). */
  conversationId?: string
  /** Called when the first send creates a conversation. */
  onConversationCreated?: (id: string) => void
  /** Called when a turn finishes, so the list can refresh its auto-title/order. */
  onTurnComplete?: () => void
  /** Called when the live response creates or changes an artifact (opens the panel). */
  onArtifact?: (artifact: { id: string; version: number }) => void
}

const Chat: React.FC<ChatProps> = ({
  conversationId,
  onConversationCreated,
  onTurnComplete,
  onArtifact,
}) => {
  const activeIdRef = useRef<string | undefined>(conversationId)
  const createdIdRef = useRef<string | undefined>(undefined)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [hasReceivedFirstToken, setHasReceivedFirstToken] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // Auto-scroll to bottom when messages change
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages])

  // Grow the composer with its content (capped; scrolls beyond that)
  useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [input])

  // Load only this conversation's messages
  useEffect(() => {
    syncBrowserTimezone().catch((err) => console.warn('Timezone sync failed:', err))
    activeIdRef.current = conversationId
    // A conversation this chat just created has nothing to load yet (and its stream is live).
    if (!conversationId || createdIdRef.current === conversationId) return
    let cancelled = false
    getConversationMessages(conversationId)
      .then((history) => {
        if (!cancelled) setMessages(history)
      })
      .catch((err) => console.error('Failed to load history:', err))
    return () => {
      cancelled = true
    }
  }, [conversationId])

  const handleSend = useCallback(async () => {
    if (!input.trim() || isStreaming) return

    const userMsg: Message = {
      sender: 'USER',
      text: input,
      content: [{ type: 'text', text: input }],
      timestamp: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, userMsg])
    setInput('')
    setIsStreaming(true)
    setHasReceivedFirstToken(false)

    try {
      let targetId = activeIdRef.current
      if (!targetId) {
        const created = await createConversation()
        targetId = created.id
        activeIdRef.current = targetId
        createdIdRef.current = targetId
        onConversationCreated?.(targetId)
      }
      const token = localStorage.getItem('token')
      const response = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: token ? `Bearer ${token}` : '',
        },
        body: JSON.stringify({ message: input, conversation_id: targetId }),
      })

      if (response.status === 401) {
        handleUnauthorized()
        return
      }
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }

      const reader = response.body?.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      // Add empty assistant message that we'll stream into
      setMessages((prev) => [
        ...prev,
        {
          sender: 'ASSISTANT',
          text: '',
          content: [],
          timestamp: new Date().toISOString(),
        },
      ])

      if (reader) {
        // eslint-disable-next-line no-constant-condition
        while (true) {
          const { done, value } = await reader.read()
          if (done) break

          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split('\n')
          // Keep the last partial line in the buffer
          buffer = lines.pop() || ''

          for (const line of lines) {
            if (!line.trim()) continue
            try {
              const delta: ContentDelta = JSON.parse(line)
              if (delta.type === 'artifact' && delta.id && delta.version) {
                onArtifact?.({ id: delta.id, version: delta.version })
              }
              setMessages((prev) => {
                const next = [...prev]
                const lastMsg = next[next.length - 1]
                if (lastMsg.sender !== 'ASSISTANT') return next

                const updatedContent = applyDelta(lastMsg.content, delta)
                next[next.length - 1] = {
                  ...lastMsg,
                  content: updatedContent,
                  text: answerText(updatedContent),
                }
                return next
              })
              // Mark first token received
              setHasReceivedFirstToken(true)
            } catch (e) {
              console.warn('Failed to parse delta:', line, e)
            }
          }
        }
      }
    } catch (err) {
      console.error('Chat error:', err)
      setMessages((prev) => [
        ...prev,
        {
          sender: 'ASSISTANT',
          text: 'Sorry, something went wrong.',
          content: [{ type: 'text', text: 'Sorry, something went wrong.' }],
          timestamp: new Date().toISOString(),
        },
      ])
    } finally {
      setIsStreaming(false)
      setIsStopping(false)
      setHasReceivedFirstToken(false)
      onTurnComplete?.()
    }
  }, [input, isStreaming, onConversationCreated, onTurnComplete, onArtifact])

  // Stop the run; the stream then ends with what was done so far.
  const handleStop = useCallback(async () => {
    const id = activeIdRef.current
    if (!id || isStopping) return
    setIsStopping(true)
    try {
      await stopRun(id)
    } catch (err) {
      console.warn('Stop failed (the run may have just finished):', err)
      setIsStopping(false)
    }
  }, [isStopping])

  // Determine if we should show the global thinking indicator:
  // streaming is active and no first token yet
  const showGlobalThinking = isStreaming && !hasReceivedFirstToken

  const canSend = input.trim().length > 0 && !isStreaming

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto pr-1">
        {messages.length === 0 && !isStreaming ? (
          <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
            <div className="flex size-10 items-center justify-center rounded-xl bg-accent-soft text-accent-soft-foreground">
              <Sparkles className="size-5" />
            </div>
            <div>
              <p className="font-medium">How can I help today?</p>
              <p className="mt-1 text-sm text-muted">Try one of these to get started.</p>
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              {SUGGESTIONS.map((s) => (
                <Button
                  key={s}
                  size="sm"
                  variant="secondary"
                  onPress={() => {
                    setInput(s)
                    inputRef.current?.focus()
                  }}
                >
                  {s}
                </Button>
              ))}
            </div>
          </div>
        ) : (
          <div className={`${COLUMN} space-y-6 px-1 pb-6 pt-2`}>
            {messages.map((m, i) => (
              <MessageBubble
                key={i}
                message={m}
                isLive={isStreaming && i === messages.length - 1 && m.sender === 'ASSISTANT'}
              />
            ))}
            {/* Global thinking indicator: streaming started, no token yet */}
            {showGlobalThinking && messages[messages.length - 1]?.sender === 'USER' && (
              <ThinkingAnimation size="sm" text="Working" />
            )}
          </div>
        )}
      </div>

      <div
        className={`${COLUMN} mt-2 flex items-end gap-2 rounded-2xl border border-border bg-surface p-2 shadow-surface focus-within:border-accent`}
      >
        <TextArea
          ref={inputRef}
          aria-label="Message"
          rows={1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              handleSend()
            }
          }}
          placeholder="Message LifeOS…"
          disabled={isStreaming}
          className="max-h-[200px] min-h-9 flex-1 resize-none border-0 bg-transparent px-2 py-1.5 shadow-none outline-none focus-visible:ring-0"
        />
        {isStreaming ? (
          <Button
            isIconOnly
            variant="secondary"
            aria-label="Stop"
            isDisabled={isStopping}
            onPress={handleStop}
            className="shrink-0 rounded-xl"
          >
            <Square className="size-3.5 fill-current" />
          </Button>
        ) : (
          <Button
            isIconOnly
            aria-label="Send message"
            isDisabled={!canSend}
            onPress={handleSend}
            className="shrink-0 rounded-xl"
          >
            <ArrowUp className="size-4" />
          </Button>
        )}
      </div>
    </div>
  )
}

export default Chat
