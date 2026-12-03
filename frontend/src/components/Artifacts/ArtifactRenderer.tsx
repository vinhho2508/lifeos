import React, { useMemo } from 'react'
import TextBlock from '@/components/Chat/ContentBlocks/TextBlock'
import { ArtifactType } from '@/services/artifactsApi'
import { IFRAME_SANDBOX, sandboxedDocument } from './sandbox'

interface ArtifactRendererProps {
  type: ArtifactType
  content: string
  title: string
}

/**
 * The only place artifact content is rendered.
 * Markdown: react-markdown without raw HTML (embedded HTML stays inert text).
 * HTML: a sandboxed iframe with an opaque origin and a CSP (see sandbox.ts); never
 * dangerouslySetInnerHTML.
 */
const ArtifactRenderer: React.FC<ArtifactRendererProps> = ({ type, content, title }) => {
  const srcDoc = useMemo(() => (type === 'html' ? sandboxedDocument(content) : ''), [type, content])

  if (type === 'html') {
    return (
      <iframe
        title={title}
        sandbox={IFRAME_SANDBOX}
        srcDoc={srcDoc}
        referrerPolicy="no-referrer"
        className="h-full min-h-[60vh] w-full flex-1 rounded-lg border border-border bg-white"
      />
    )
  }
  return (
    <div className="text-sm leading-relaxed">
      <TextBlock text={content} />
    </div>
  )
}

export default ArtifactRenderer
