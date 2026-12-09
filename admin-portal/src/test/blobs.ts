import { vi } from 'vitest'

/** jsdom has no object URLs. This installs spies that record the Blob behind each URL, and an anchor-click
 *  spy that records the download filename, so tests can check types, revocation and filenames. */
export function installBlobSpies() {
  const created: Array<{ url: string; blob: Blob }> = []
  const downloads: Array<{ href: string; filename: string }> = []
  let n = 0
  const create = vi.fn((blob: Blob) => {
    n += 1
    const url = `blob:fake-${n}`
    created.push({ url, blob })
    return url
  })
  const revoke = vi.fn()
  Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push({ href: this.href, filename: this.download })
  })
  return {
    created,
    downloads,
    create,
    revoke,
    restore() {
      // The URL spies stay (harmless no-ops): a component still mounted is unmounted by the shared cleanup,
      // which runs after this and may revoke a preview URL.
      click.mockRestore()
    },
  }
}
