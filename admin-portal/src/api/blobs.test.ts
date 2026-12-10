import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOWNLOAD_REVOKE_DELAY_MS, idDocumentFilename, previewTypeOf, rebuildPreview, saveBlob } from './blobs'
import { installBlobSpies } from '../test/blobs'

describe('previewTypeOf (A-9 allowlist)', () => {
  it.each(['image/jpeg', 'image/png'])('%s is previewable', (type) => {
    expect(previewTypeOf(type)).toBe(type)
  })
  it.each(['application/pdf', 'image/svg+xml', 'text/html', 'image/gif', 'image/png2', '', 'application/octet-stream', 'image/jpeg; x'])(
    '%j is download only',
    (type) => {
      expect(previewTypeOf(type)).toBeNull()
    },
  )
})

describe('previewTypeOf expects the canonical form', () => {
  // client.download() lower-cases the Content-Type and drops its parameters (client.test.ts), so the
  // allowlist is an exact match on that form: a differently cased value is not a match here.
  it('is an exact, case-sensitive match', () => {
    expect(previewTypeOf('IMAGE/PNG')).toBeNull()
    expect(previewTypeOf('image/png')).toBe('image/png')
  })
})

describe('rebuildPreview', () => {
  it('carries exactly the allowlisted type', () => {
    expect(rebuildPreview(new Blob(['x'], { type: 'text/html' }), 'image/png').type).toBe('image/png')
  })
})

describe('idDocumentFilename', () => {
  it.each([
    ['application/pdf', 'id-document-5.pdf'],
    ['image/png', 'id-document-5.png'],
    ['image/jpeg', 'id-document-5.jpg'],
    ['text/html', 'id-document-5.bin'],
  ])('%s', (type, name) => {
    expect(idDocumentFilename(5, type)).toBe(name)
  })
})

describe('saveBlob', () => {
  let spies: ReturnType<typeof installBlobSpies>
  beforeEach(() => {
    vi.useFakeTimers()
    spies = installBlobSpies()
  })
  afterEach(() => {
    spies.restore()
    vi.useRealTimers()
  })

  it('saves an opaque binary under the given name and revokes after a delay', () => {
    saveBlob(new Blob(['x'], { type: 'text/html' }), 'file.csv')
    expect(spies.created[0]?.blob.type).toBe('application/octet-stream')
    expect(spies.downloads).toEqual([{ href: 'blob:fake-1', filename: 'file.csv' }])
    expect(spies.revoke).not.toHaveBeenCalled()
    vi.advanceTimersByTime(DOWNLOAD_REVOKE_DELAY_MS - 1)
    expect(spies.revoke).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(spies.revoke).toHaveBeenCalledWith('blob:fake-1')
    expect(document.querySelector('a[download]')).toBeNull() // the link does not linger
  })
})
