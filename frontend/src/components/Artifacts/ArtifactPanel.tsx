import React, { useCallback, useEffect, useRef, useState } from 'react'
import ArtifactViewer from './ArtifactViewer'

export interface OpenArtifact {
  id: string
  version?: number
}

interface ArtifactPanelProps {
  artifact: OpenArtifact
  onClose: () => void
}

const WIDTH_KEY = 'lifeos.artifactPanelWidth'
const MIN_WIDTH = 320
const DEFAULT_WIDTH = 520

function savedWidth(): number {
  const value = Number(localStorage.getItem(WIDTH_KEY))
  return Number.isFinite(value) && value >= MIN_WIDTH ? value : DEFAULT_WIDTH
}

/**
 * Right-hand artifact panel beside the chat, resizable by dragging its left edge (width is
 * remembered). Below the md breakpoint it covers the screen instead.
 */
const ArtifactPanel: React.FC<ArtifactPanelProps> = ({ artifact, onClose }) => {
  const [width, setWidth] = useState(savedWidth)
  const dragging = useRef(false)
  const [isDragging, setIsDragging] = useState(false)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const onPointerMove = useCallback((e: PointerEvent) => {
    if (!dragging.current) return
    const max = Math.max(MIN_WIDTH, window.innerWidth * 0.75)
    setWidth(Math.min(max, Math.max(MIN_WIDTH, window.innerWidth - e.clientX - 24)))
  }, [])

  const stopDrag = useCallback(() => {
    if (!dragging.current) return
    dragging.current = false
    setIsDragging(false)
    document.body.style.userSelect = ''
    setWidth((w) => {
      localStorage.setItem(WIDTH_KEY, String(Math.round(w)))
      return w
    })
  }, [])

  useEffect(() => {
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', stopDrag)
    return () => {
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', stopDrag)
    }
  }, [onPointerMove, stopDrag])

  return (
    <aside
      aria-label="Artifact"
      style={{ '--panel-width': `${width}px` } as React.CSSProperties}
      className="fixed inset-0 z-40 flex bg-background p-4 md:relative md:inset-auto md:z-auto md:w-[var(--panel-width)] md:shrink-0 md:bg-transparent md:p-0 md:pl-3"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize artifact panel"
        onPointerDown={(e) => {
          e.preventDefault()
          dragging.current = true
          setIsDragging(true)
          document.body.style.userSelect = 'none'
        }}
        className="absolute inset-y-0 left-0 hidden w-3 cursor-col-resize md:block"
      >
        <div className="mx-auto h-full w-px bg-border" />
      </div>
      {/* While dragging, the iframe would swallow pointer events; this cover keeps them. */}
      {isDragging && <div className="fixed inset-0 z-50 cursor-col-resize" />}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col rounded-xl border border-border bg-surface p-3 shadow-surface">
        <ArtifactViewer
          key={`${artifact.id}:${artifact.version ?? ''}`}
          id={artifact.id}
          version={artifact.version}
          onClose={onClose}
        />
      </div>
    </aside>
  )
}

export default ArtifactPanel
