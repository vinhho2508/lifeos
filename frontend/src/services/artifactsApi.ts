import api from './api'

export type ArtifactType = 'markdown' | 'html'
export type ArtifactSource = 'agent' | 'manual' | 'cron'

export interface Artifact {
  id: string
  title: string
  description: string | null
  type: ArtifactType
  source: ArtifactSource
  source_conversation_id: string | null
  cron_job_name: string | null
  current_version: number
  created_at: string
  updated_at: string
}

export interface ArtifactVersion {
  version: number
  /** This version's own format; an artifact can switch between Markdown and HTML. */
  type: ArtifactType
  size_bytes: number
  created_by: ArtifactSource
  note: string | null
  created_at: string
}

export interface ArtifactDetail extends Artifact {
  /** Newest first. */
  versions: ArtifactVersion[]
}

export interface ArtifactContent {
  id: string
  version: number
  type: ArtifactType
  content: string
}

export const ACCEPTED_ARTIFACT_FILES = '.md,.markdown,.html,.htm'

export async function listArtifacts(query?: string): Promise<Artifact[]> {
  const { data } = await api.get('/artifacts', { params: query ? { query } : {} })
  return data
}

export async function getArtifact(id: string): Promise<ArtifactDetail> {
  const { data } = await api.get(`/artifacts/${id}`)
  return data
}

export async function getArtifactContent(id: string, version?: number): Promise<ArtifactContent> {
  const { data } = await api.get(`/artifacts/${id}/content`, {
    params: version ? { version } : {},
  })
  return data
}

export async function createArtifact(body: {
  title: string
  type: ArtifactType
  content: string
  description?: string
}): Promise<ArtifactDetail> {
  const { data } = await api.post('/artifacts', body)
  return data
}

export async function uploadArtifact(file: File, title?: string): Promise<ArtifactDetail> {
  const formData = new FormData()
  formData.append('file', file)
  if (title) formData.append('title', title)
  const { data } = await api.post('/artifacts/upload', formData)
  return data
}

export async function saveArtifactVersion(
  id: string,
  content: string,
  note?: string,
  /** Format of the new version; the artifact's current format when omitted. */
  type?: ArtifactType,
): Promise<ArtifactDetail> {
  const { data } = await api.post(`/artifacts/${id}/versions`, { content, note, type })
  return data
}

export async function restoreArtifactVersion(id: string, version: number): Promise<ArtifactDetail> {
  const { data } = await api.post(`/artifacts/${id}/restore`, { version })
  return data
}

export async function renameArtifact(id: string, title: string): Promise<Artifact> {
  const { data } = await api.patch(`/artifacts/${id}`, { title })
  return data
}

export async function deleteArtifact(id: string): Promise<void> {
  await api.delete(`/artifacts/${id}`)
}
