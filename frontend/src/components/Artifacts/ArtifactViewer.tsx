import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Chip, Spinner, TextArea, toast } from '@heroui/react'
import { Check, Code, Copy, Download, Eye, ExternalLink, History, Pencil, X } from 'lucide-react'
import { format } from 'date-fns'
import {
  ArtifactContent,
  ArtifactDetail,
  getArtifact,
  getArtifactContent,
  restoreArtifactVersion,
  saveArtifactVersion,
} from '@/services/artifactsApi'
import { errorDetail } from '@/services/documentsApi'
import ArtifactRenderer from './ArtifactRenderer'

type Mode = 'preview' | 'source' | 'edit'

interface ArtifactViewerProps {
  id: string
  /** Version to show first; the current one when omitted. */
  version?: number
  /** Called when the shown version changes (e.g. to keep ?v= in the URL). */
  onVersionChange?: (version: number) => void
  /** Called after a save/restore so lists can refresh. */
  onChanged?: (detail: ArtifactDetail) => void
  onClose?: () => void
  /** Show the "open full page" link (hidden on the full page itself). */
  showFullPageLink?: boolean
}

const SOURCE_LABEL = { agent: 'assistant', manual: 'you', cron: 'scheduled job' } as const

function fileName(detail: ArtifactDetail, type: ArtifactContent['type']): string {
  const base = detail.title.replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '') || 'artifact'
  return `${base}.${type === 'html' ? 'html' : 'md'}`
}

const ArtifactViewer: React.FC<ArtifactViewerProps> = ({
  id,
  version,
  onVersionChange,
  onChanged,
  onClose,
  showFullPageLink = true,
}) => {
  const [detail, setDetail] = useState<ArtifactDetail | null>(null)
  const [shown, setShown] = useState<ArtifactContent | null>(null)
  const [selected, setSelected] = useState<number | undefined>(version)
  const [mode, setMode] = useState<Mode>('preview')
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => setSelected(version), [version])

  useEffect(() => {
    let cancelled = false
    setError(null)
    getArtifact(id)
      .then((d) => !cancelled && setDetail(d))
      .catch((err) => !cancelled && setError(errorDetail(err, 'Could not load the artifact.')))
    return () => {
      cancelled = true
    }
  }, [id])

  useEffect(() => {
    let cancelled = false
    setShown(null)
    getArtifactContent(id, selected)
      .then((c) => !cancelled && setShown(c))
      .catch((err) => !cancelled && setError(errorDetail(err, 'Could not load this version.')))
    return () => {
      cancelled = true
    }
  }, [id, selected])

  const pick = useCallback(
    (v: number) => {
      setSelected(v)
      setMode('preview')
      onVersionChange?.(v)
    },
    [onVersionChange],
  )

  const applyChange = (next: ArtifactDetail) => {
    setDetail(next)
    onChanged?.(next)
    pick(next.current_version)
  }

  const save = async () => {
    setBusy(true)
    try {
      // The draft is the shown version's source, so it keeps that version's format.
      applyChange(await saveArtifactVersion(id, draft, undefined, shown?.type))
      toast.success('Saved as a new version')
    } catch (err) {
      toast.danger('Could not save', { description: errorDetail(err, 'Please try again.') })
    } finally {
      setBusy(false)
    }
  }

  const restore = async () => {
    if (!shown) return
    setBusy(true)
    try {
      applyChange(await restoreArtifactVersion(id, shown.version))
      toast.success(`Restored v${shown.version} as the current version`)
    } catch (err) {
      toast.danger('Could not restore', { description: errorDetail(err, 'Please try again.') })
    } finally {
      setBusy(false)
    }
  }

  const copy = async () => {
    if (!shown) return
    await navigator.clipboard.writeText(shown.content)
    toast.success('Copied')
  }

  const download = () => {
    if (!shown || !detail) return
    const mime = shown.type === 'html' ? 'text/html' : 'text/markdown'
    const url = URL.createObjectURL(new Blob([shown.content], { type: `${mime};charset=utf-8` }))
    const a = document.createElement('a')
    a.href = url
    a.download = fileName(detail, shown.type)
    a.click()
    URL.revokeObjectURL(url)
  }

  if (error && !detail) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-sm text-muted">
        <p>{error}</p>
        {onClose && (
          <Button size="sm" variant="secondary" onPress={onClose}>
            Close
          </Button>
        )}
      </div>
    )
  }

  const isOld = !!detail && !!shown && shown.version !== detail.current_version
  const versionInfo = detail?.versions.find((v) => v.version === shown?.version)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-semibold" title={detail?.title}>
            {detail?.title ?? 'Loading…'}
          </h2>
          {versionInfo && (
            <p className="truncate text-xs text-muted">
              v{versionInfo.version} ·{' '}
              {format(new Date(versionInfo.created_at), 'd MMM yyyy HH:mm')} · by{' '}
              {SOURCE_LABEL[versionInfo.created_by]}
              {versionInfo.note && ` · ${versionInfo.note}`}
            </p>
          )}
        </div>
        {/* The shown version's format: older versions may differ from the current one. */}
        {(shown || detail) && (
          <Chip size="sm" variant="soft">
            {(shown?.type ?? detail?.type) === 'html' ? 'HTML' : 'Markdown'}
          </Chip>
        )}
        {detail && detail.versions.length > 1 && (
          <label className="flex items-center gap-1 text-xs text-muted">
            <History className="size-3.5" aria-hidden />
            <span className="sr-only">Version</span>
            <select
              className="rounded-md border border-border bg-surface px-1.5 py-1 text-xs text-foreground"
              value={shown?.version ?? detail.current_version}
              onChange={(e) => pick(Number(e.target.value))}
            >
              {detail.versions.map((v) => (
                <option key={v.version} value={v.version}>
                  v{v.version}
                  {v.version === detail.current_version ? ' (current)' : ''} ·{' '}
                  {format(new Date(v.created_at), 'd MMM HH:mm')}
                </option>
              ))}
            </select>
          </label>
        )}
        {onClose && (
          <Button isIconOnly size="sm" variant="ghost" aria-label="Close" onPress={onClose}>
            <X className="size-4" />
          </Button>
        )}
      </header>

      <div className="flex flex-wrap items-center gap-1 py-2">
        <div className="flex rounded-lg border border-border p-0.5" role="group" aria-label="View">
          {(
            [
              ['preview', Eye, 'Preview'],
              ['source', Code, 'Source'],
            ] as const
          ).map(([m, Icon, label]) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`flex items-center gap-1 rounded-md px-2 py-1 text-xs ${
                mode === m ? 'bg-surface-secondary font-medium' : 'text-muted hover:text-foreground'
              }`}
            >
              <Icon className="size-3.5" aria-hidden />
              {label}
            </button>
          ))}
        </div>
        <div className="flex-1" />
        {isOld && (
          <Button size="sm" variant="secondary" isPending={busy} onPress={restore}>
            Restore v{shown?.version}
          </Button>
        )}
        {mode === 'edit' ? (
          <>
            <Button size="sm" variant="ghost" onPress={() => setMode('source')}>
              Cancel
            </Button>
            <Button
              size="sm"
              isPending={busy}
              isDisabled={!draft.trim() || draft === shown?.content}
              onPress={save}
            >
              <Check className="size-3.5" /> Save
            </Button>
          </>
        ) : (
          <>
            <Button
              size="sm"
              variant="ghost"
              isDisabled={!shown}
              onPress={() => {
                setDraft(shown?.content ?? '')
                setMode('edit')
              }}
            >
              <Pencil className="size-3.5" /> Edit
            </Button>
            <Button isIconOnly size="sm" variant="ghost" aria-label="Copy" onPress={copy}>
              <Copy className="size-3.5" />
            </Button>
            <Button isIconOnly size="sm" variant="ghost" aria-label="Download" onPress={download}>
              <Download className="size-3.5" />
            </Button>
            {showFullPageLink && (
              <Link
                to={`/artifacts/${id}${shown ? `?v=${shown.version}` : ''}`}
                aria-label="Open full page"
                className="flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-secondary hover:text-foreground"
              >
                <ExternalLink className="size-3.5" />
              </Link>
            )}
          </>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto">
        {!shown || !detail ? (
          <div className="flex flex-1 items-center justify-center">
            <Spinner size="sm" />
          </div>
        ) : mode === 'preview' ? (
          <ArtifactRenderer type={shown.type} content={shown.content} title={detail.title} />
        ) : mode === 'source' ? (
          <pre className="flex-1 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-surface-secondary p-3 font-mono text-xs">
            {shown.content}
          </pre>
        ) : (
          <TextArea
            aria-label="Artifact source"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            className="min-h-[50vh] flex-1 resize-none font-mono text-xs"
          />
        )}
      </div>
    </div>
  )
}

export default ArtifactViewer
