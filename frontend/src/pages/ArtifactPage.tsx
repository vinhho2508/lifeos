import React, { useCallback } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import ArtifactViewer from '@/components/Artifacts/ArtifactViewer'

/** Full-page artifact view at /artifacts/:id (?v= picks a version); Slack links land here. */
const ArtifactPage: React.FC = () => {
  const { id } = useParams<{ id: string }>()
  const [params, setParams] = useSearchParams()
  const v = Number(params.get('v'))
  const version = Number.isInteger(v) && v > 0 ? v : undefined

  const onVersionChange = useCallback(
    (next: number) => setParams({ v: String(next) }, { replace: true }),
    [setParams],
  )

  if (!id) return null
  return (
    <div className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 flex-col px-4 py-5 md:px-8 md:py-6">
      <Link
        to="/artifacts"
        className="mb-3 flex w-fit items-center gap-1 text-sm text-muted hover:text-foreground"
      >
        <ArrowLeft className="size-4" /> All artifacts
      </Link>
      <ArtifactViewer
        id={id}
        version={version}
        onVersionChange={onVersionChange}
        showFullPageLink={false}
      />
    </div>
  )
}

export default ArtifactPage
