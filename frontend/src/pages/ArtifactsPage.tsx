import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Card, Chip, Input, Modal, Spinner, toast } from '@heroui/react'
import { Check, FileCode2, FileText, Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import Page from '@/components/Layout/Page'
import NewArtifactDialog from '@/components/Artifacts/NewArtifactDialog'
import { Artifact, deleteArtifact, listArtifacts, renameArtifact } from '@/services/artifactsApi'
import { errorDetail } from '@/services/documentsApi'

const SOURCE_LABEL = { agent: 'Assistant', manual: 'Manual', cron: 'Scheduled' } as const

const ArtifactsPage: React.FC = () => {
  const [artifacts, setArtifacts] = useState<Artifact[] | null>(null)
  const [query, setQuery] = useState('')
  const [creating, setCreating] = useState(false)
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const [toDelete, setToDelete] = useState<Artifact | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    const timer = setTimeout(() => {
      listArtifacts(query.trim() || undefined)
        .then((rows) => !cancelled && setArtifacts(rows))
        .catch((err) => {
          if (!cancelled) setArtifacts([])
          toast.danger('Could not load artifacts', { description: errorDetail(err, '') })
        })
    }, 250)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [query])

  const saveRename = async () => {
    if (!renaming || !renaming.title.trim()) return
    try {
      const updated = await renameArtifact(renaming.id, renaming.title.trim())
      setArtifacts((rows) => (rows ?? []).map((a) => (a.id === updated.id ? updated : a)))
      setRenaming(null)
    } catch (err) {
      toast.danger('Could not rename', { description: errorDetail(err, 'Please try again.') })
    }
  }

  const confirmDelete = async () => {
    if (!toDelete) return
    setBusy(true)
    try {
      await deleteArtifact(toDelete.id)
      setArtifacts((rows) => (rows ?? []).filter((a) => a.id !== toDelete.id))
      toast.success('Deleted', { description: toDelete.title })
      setToDelete(null)
    } catch (err) {
      toast.danger('Could not delete', { description: errorDetail(err, 'Please try again.') })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page
      title="Artifacts"
      description="Documents and pages made in chat, by scheduled jobs, or by you."
      actions={
        <Button size="sm" onPress={() => setCreating(true)}>
          <Plus className="size-4" /> New
        </Button>
      }
    >
      <div className="relative mb-4">
        <Search
          className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted"
          aria-hidden
        />
        <Input
          aria-label="Search artifacts"
          placeholder="Search by title or description"
          fullWidth
          className="pl-9"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      {artifacts === null ? (
        <div className="flex justify-center py-12">
          <Spinner />
        </div>
      ) : artifacts.length === 0 ? (
        <Card className="items-center py-12 text-center text-sm text-muted">
          {query
            ? 'No artifacts match.'
            : 'No artifacts yet. Ask the chat for a report or page, or create one with New.'}
        </Card>
      ) : (
        <Card className="p-0">
          <ul className="divide-y divide-border">
            {artifacts.map((a) => {
              const Icon = a.type === 'html' ? FileCode2 : FileText
              const isRenaming = renaming?.id === a.id
              return (
                <li key={a.id} className="flex items-center gap-3 px-4 py-3">
                  <Icon className="size-4 shrink-0 text-muted" aria-hidden />
                  <div className="min-w-0 flex-1">
                    {isRenaming ? (
                      <form
                        className="flex gap-1"
                        onSubmit={(e) => {
                          e.preventDefault()
                          saveRename()
                        }}
                      >
                        <Input
                          aria-label="Title"
                          autoFocus
                          fullWidth
                          maxLength={200}
                          value={renaming.title}
                          onChange={(e) => setRenaming({ id: a.id, title: e.target.value })}
                          onKeyDown={(e) => e.key === 'Escape' && setRenaming(null)}
                        />
                        <Button isIconOnly size="sm" type="submit" aria-label="Save title">
                          <Check className="size-4" />
                        </Button>
                        <Button
                          isIconOnly
                          size="sm"
                          variant="ghost"
                          aria-label="Cancel"
                          onPress={() => setRenaming(null)}
                        >
                          <X className="size-4" />
                        </Button>
                      </form>
                    ) : (
                      <Link
                        to={`/artifacts/${a.id}`}
                        className="block truncate font-medium hover:underline"
                      >
                        {a.title}
                      </Link>
                    )}
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                      <span>{a.type === 'html' ? 'HTML' : 'Markdown'}</span>
                      <span>·</span>
                      <span>v{a.current_version}</span>
                      <span>·</span>
                      <span>
                        updated {formatDistanceToNow(new Date(a.updated_at), { addSuffix: true })}
                      </span>
                      {a.description && <span className="truncate">· {a.description}</span>}
                    </div>
                  </div>
                  <Chip size="sm" variant="soft" className="hidden sm:inline-flex">
                    {SOURCE_LABEL[a.source]}
                  </Chip>
                  {!isRenaming && (
                    <div className="flex shrink-0 gap-1">
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        aria-label="Rename"
                        onPress={() => setRenaming({ id: a.id, title: a.title })}
                      >
                        <Pencil className="size-4" />
                      </Button>
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        aria-label="Delete"
                        onPress={() => setToDelete(a)}
                      >
                        <Trash2 className="size-4" />
                      </Button>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </Card>
      )}

      <NewArtifactDialog
        isOpen={creating}
        onOpenChange={setCreating}
        onCreated={(created) => setArtifacts((rows) => [created, ...(rows ?? [])])}
      />

      <Modal>
        <Modal.Backdrop isOpen={toDelete !== null} onOpenChange={(o) => !o && setToDelete(null)}>
          <Modal.Container size="sm">
            <Modal.Dialog>
              <Modal.Header>
                <Modal.Heading>Delete artifact?</Modal.Heading>
              </Modal.Header>
              <Modal.Body>
                <p className="text-sm">
                  “{toDelete?.title}” and all its versions will be deleted. This can’t be undone.
                </p>
              </Modal.Body>
              <Modal.Footer>
                <Button variant="secondary" onPress={() => setToDelete(null)}>
                  Cancel
                </Button>
                <Button variant="danger" isPending={busy} onPress={confirmDelete}>
                  Delete
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal>
    </Page>
  )
}

export default ArtifactsPage
