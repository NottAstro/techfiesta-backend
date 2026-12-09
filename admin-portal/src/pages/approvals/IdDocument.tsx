import { useEffect, useState } from 'react'
import { fetchIdDocument } from '../../api/approvals'
import type { ExternalRequest } from '../../api/approvals'
import { idDocumentFilename, previewTypeOf, rebuildPreview, saveBlob } from '../../api/blobs'
import type { PreviewType } from '../../api/blobs'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { ErrorState, Loading } from '../../components/states/States'

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; blob: Blob; contentType: string; preview: { url: string; type: PreviewType } | null }

/** The submitted ID document (A-9). The file is fetched as a blob. Only image/jpeg and image/png are
 *  previewed, rebuilt as a Blob with that exact type and shown through <img> alone. Anything else (a PDF,
 *  or a type the server should never send) is download-only under a filename the SPA sets. The preview URL
 *  is revoked when this component unmounts, which happens when its dialog closes. */
export function IdDocument({ request, onClose }: { request: ExternalRequest; onClose: () => void }) {
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [imageFailed, setImageFailed] = useState(false)

  useEffect(() => {
    let cancelled = false
    let url: string | null = null
    setState({ kind: 'loading' })
    setImageFailed(false)
    fetchIdDocument(request.id)
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const type = previewTypeOf(contentType)
        let preview: { url: string; type: PreviewType } | null = null
        if (type !== null) {
          url = URL.createObjectURL(rebuildPreview(blob, type))
          preview = { url, type }
        }
        setState({ kind: 'ready', blob, contentType, preview })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setState({
          kind: 'error',
          message: error instanceof ApiError ? (presentError(error).action === 'no-access' ? error.message : presentError(error).message) : 'Something went wrong. Try again.',
        })
      })
    return () => {
      cancelled = true
      if (url !== null) URL.revokeObjectURL(url)
    }
  }, [request.id, attempt])

  return (
    <div>
      <p>{request.name}</p>
      {state.kind === 'loading' && <Loading label="Loading the document…" />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={() => setAttempt((n) => n + 1)} />}
      {state.kind === 'ready' && (
        <>
          {state.preview !== null && !imageFailed && (
            <p>
              <img src={state.preview.url} alt={`ID document submitted by ${request.name}`} className="id-document" onError={() => setImageFailed(true)} />
            </p>
          )}
          {state.preview !== null && imageFailed && <p role="alert">The image could not be displayed. Download it instead.</p>}
          {state.preview === null && <p>This file cannot be previewed here. Download it to open it.</p>}
          <p>
            <button type="button" onClick={() => saveBlob(state.blob, idDocumentFilename(request.id, state.contentType))}>
              Download
            </button>{' '}
            <button type="button" className="button-secondary" onClick={onClose}>
              Close
            </button>
          </p>
        </>
      )}
      {state.kind !== 'ready' && (
        <p>
          <button type="button" className="button-secondary" onClick={onClose}>
            Close
          </button>
        </p>
      )}
    </div>
  )
}
