import React, { useRef, useState } from 'react'
import { Button, Input, Label, Modal, TextArea, toast } from '@heroui/react'
import { ClipboardPaste, FileUp } from 'lucide-react'
import {
  ACCEPTED_ARTIFACT_FILES,
  ArtifactDetail,
  ArtifactType,
  createArtifact,
  uploadArtifact,
} from '@/services/artifactsApi'
import { errorDetail } from '@/services/documentsApi'
import SelectField from '@/components/forms/SelectField'

interface NewArtifactDialogProps {
  isOpen: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (artifact: ArtifactDetail) => void
}

type Tab = 'paste' | 'upload'

const TYPE_OPTIONS = [
  { value: 'markdown', label: 'Markdown' },
  { value: 'html', label: 'HTML' },
]

/** Create an artifact by pasting Markdown/HTML or uploading a .md/.html file. */
const NewArtifactDialog: React.FC<NewArtifactDialogProps> = ({
  isOpen,
  onOpenChange,
  onCreated,
}) => {
  const [tab, setTab] = useState<Tab>('paste')
  const [title, setTitle] = useState('')
  const [type, setType] = useState<ArtifactType>('markdown')
  const [content, setContent] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const reset = () => {
    setTitle('')
    setContent('')
    setFile(null)
    setType('markdown')
    if (fileRef.current) fileRef.current.value = ''
  }

  const canSubmit =
    tab === 'paste' ? title.trim().length > 0 && content.trim().length > 0 : file !== null

  const submit = async () => {
    setBusy(true)
    try {
      const created =
        tab === 'paste'
          ? await createArtifact({ title: title.trim(), type, content })
          : await uploadArtifact(file as File, title.trim() || undefined)
      onCreated(created)
      toast.success('Artifact created', { description: created.title })
      reset()
      onOpenChange(false)
    } catch (err) {
      toast.danger('Could not create the artifact', {
        description: errorDetail(err, 'Please try again.'),
      })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal>
      <Modal.Backdrop isOpen={isOpen} onOpenChange={onOpenChange}>
        <Modal.Container size="lg">
          <Modal.Dialog>
            <Modal.CloseTrigger />
            <Modal.Header>
              <Modal.Heading>New artifact</Modal.Heading>
            </Modal.Header>
            <Modal.Body className="flex flex-col gap-4">
              <div className="flex rounded-lg border border-border p-0.5" role="group">
                {(
                  [
                    ['paste', ClipboardPaste, 'Paste'],
                    ['upload', FileUp, 'Upload file'],
                  ] as const
                ).map(([t, Icon, label]) => (
                  <button
                    key={t}
                    type="button"
                    aria-pressed={tab === t}
                    onClick={() => setTab(t)}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-sm ${
                      tab === t
                        ? 'bg-surface-secondary font-medium'
                        : 'text-muted hover:text-foreground'
                    }`}
                  >
                    <Icon className="size-4" aria-hidden />
                    {label}
                  </button>
                ))}
              </div>

              <div className="flex flex-col gap-1">
                <Label htmlFor="artifact-title">
                  Title{tab === 'upload' && ' (optional: defaults to the file name)'}
                </Label>
                <Input
                  id="artifact-title"
                  fullWidth
                  value={title}
                  maxLength={200}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </div>

              {tab === 'paste' ? (
                <>
                  <SelectField
                    label="Type"
                    value={type}
                    options={TYPE_OPTIONS}
                    onChange={(v) => setType(v as ArtifactType)}
                  />
                  <div className="flex flex-col gap-1">
                    <Label htmlFor="artifact-content">Content</Label>
                    <TextArea
                      id="artifact-content"
                      value={content}
                      onChange={(e) => setContent(e.target.value)}
                      placeholder={type === 'html' ? '<!DOCTYPE html>…' : '# Title…'}
                      className="min-h-64 font-mono text-xs"
                    />
                  </div>
                </>
              ) : (
                <label className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed border-border px-6 py-10 text-center transition-colors hover:bg-surface-secondary focus-within:ring-2 focus-within:ring-focus">
                  <FileUp className="size-6 text-muted" aria-hidden />
                  <span className="text-sm font-medium">
                    {file ? file.name : 'Choose a .md or .html file'}
                  </span>
                  <span className="text-xs text-muted">UTF-8 text, up to 2 MB.</span>
                  <input
                    ref={fileRef}
                    type="file"
                    accept={ACCEPTED_ARTIFACT_FILES}
                    className="sr-only"
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                </label>
              )}
            </Modal.Body>
            <Modal.Footer>
              <Button variant="secondary" onPress={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button isDisabled={!canSubmit} isPending={busy} onPress={submit}>
                Create
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal>
  )
}

export default NewArtifactDialog
