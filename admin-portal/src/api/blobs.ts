// A-9: blobs. A preview is rebuilt as a Blob with an allowlisted type and shown only through <img>. A blob URL
// is never used in an iframe, object, embed, a pop-up window or the page location. Everything else, PDFs and the CSV
// included, is download-only under a filename the SPA sets.

export const PREVIEW_TYPES = ['image/jpeg', 'image/png'] as const
export type PreviewType = (typeof PREVIEW_TYPES)[number]

/** The allowlisted preview type for a response's media type, or null (download only). Exact match only. */
export function previewTypeOf(contentType: string): PreviewType | null {
  return PREVIEW_TYPES.find((t) => t === contentType) ?? null
}

/** Rebuild the bytes as a Blob that carries only the allowlisted type, whatever the response declared. */
export function rebuildPreview(blob: Blob, type: PreviewType): Blob {
  return new Blob([blob], { type })
}

/** An object URL for an image preview, rebuilt with the allowlisted type. Show it through <img> alone and
 *  revoke it with URL.revokeObjectURL when the image goes away (slice 4.2a content images). */
export function previewUrl(blob: Blob, type: PreviewType): string {
  return URL.createObjectURL(rebuildPreview(blob, type))
}

/** How long a download URL stays alive after the click, so the browser can start the save. */
export const DOWNLOAD_REVOKE_DELAY_MS = 10_000

/** A filename the SPA chooses (never the server's). */
export function idDocumentFilename(accountId: number, contentType: string): string {
  const extension = contentType === 'application/pdf' ? 'pdf' : contentType === 'image/png' ? 'png' : contentType === 'image/jpeg' ? 'jpg' : 'bin'
  return `id-document-${accountId}.${extension}`
}

/** Save through an object URL and <a download>. The blob is re-typed as an opaque binary so it can never be
 *  rendered, and the URL is revoked after a short delay. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(new Blob([blob], { type: 'application/octet-stream' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.rel = 'noopener'
  link.hidden = true
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), DOWNLOAD_REVOKE_DELAY_MS)
}
