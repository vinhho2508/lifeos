import React from 'react'
import { Link } from 'react-router-dom'
import { FileCode2, FileText } from 'lucide-react'
import { ArtifactBlock } from '@/types/chat'
import { useOpenArtifact } from '@/components/Artifacts/openArtifactContext'

/** Chat card for an artifact the assistant created or changed; opens it in the side panel. */
const ArtifactCard: React.FC<{ block: ArtifactBlock }> = ({ block }) => {
  const open = useOpenArtifact()
  const Icon = block.artifact_type === 'html' ? FileCode2 : FileText
  const body = (
    <>
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent-soft-foreground">
        <Icon className="size-4" aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{block.title}</span>
        <span className="block text-xs text-muted">
          {block.artifact_type === 'html' ? 'HTML page' : 'Document'} · v{block.version} · Click to
          open
        </span>
      </span>
    </>
  )
  const className =
    'my-2 flex w-full max-w-md items-center gap-3 rounded-xl border border-border bg-surface px-3 py-2.5 text-left shadow-surface transition-colors hover:bg-surface-secondary'

  if (!open) {
    return (
      <Link to={`/artifacts/${block.id}?v=${block.version}`} className={className}>
        {body}
      </Link>
    )
  }
  return (
    <button
      type="button"
      className={className}
      onClick={() => open({ id: block.id, version: block.version })}
    >
      {body}
    </button>
  )
}

export default ArtifactCard
