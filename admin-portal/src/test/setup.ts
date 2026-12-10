import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, expect, vi } from 'vitest'
import { unmatchedRequests } from './fetchMock'

// jsdom's <dialog> has no showModal/close (A-6). Not used until P3-C; stubbed so later tests need no setup.
if (typeof HTMLDialogElement !== 'undefined') {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
    this.setAttribute('open', '')
  }
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
    this.removeAttribute('open')
    this.dispatchEvent(new Event('close'))
  }
}

afterEach(() => {
  const unmatched = unmatchedRequests.splice(0)
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  // Clear any cookie a test set.
  for (const part of document.cookie.split(';')) {
    const name = part.split('=')[0]?.trim()
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`
  }
  expect(unmatched, "requests with no mock route").toEqual([])
})
