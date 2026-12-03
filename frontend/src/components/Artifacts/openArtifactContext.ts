import { createContext, useContext } from 'react'
import type { OpenArtifact } from './ArtifactPanel'

/** Opens an artifact in the page's panel; provided by ChatPage. Null where there's no panel. */
export const OpenArtifactContext = createContext<((artifact: OpenArtifact) => void) | null>(null)

export function useOpenArtifact() {
  return useContext(OpenArtifactContext)
}
