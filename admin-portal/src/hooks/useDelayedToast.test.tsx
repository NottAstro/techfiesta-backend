import { act, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { installFetch, setCsrfCookie } from '../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../test/events'
import { fakeEvent } from '../test/fixtures'
import { renderApp } from '../test/render'
import { useDelayedToast } from './useDelayedToast'

// A delayed toast must not outlive its page: an uncleared timer fires after the test environment (or the page)
// is gone and sets state on it.

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('delayed toast timer', () => {
  it('is cleared when the page unmounts', async () => {
    const event = fakeEvent({ staff: [] })
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [`GET ${EVENT_URL(event.id)}`]: evReply(event),
      'GET /api/admin/accounts/lookup?q=newt': { json: { ok: true, truncated: false, results: [{ id: 50, name: 'Newt Volunteer', role: 'VOLUNTEER', email: 'newt@example.invalid' }] } },
      [`POST ${EVENT_URL(event.id)}/staff`]: { status: 201, json: { ok: true, assignment: { assignment_id: 11, account_id: 50, name: 'Newt Volunteer', kind: 'VOLUNTEER', assigned_at: '2027-02-01T00:00:00+05:30', effective: true } } },
    })
    const user = userEvent.setup()
    const view = renderApp(`/events/${event.id}/staff`)
    await user.type(await screen.findByLabelText(/Search Event Coordinators and Volunteers/), 'newt')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    const assign = await screen.findByRole('button', { name: 'Assign Newt Volunteer' })

    const set = vi.spyOn(window, 'setTimeout')
    const clear = vi.spyOn(window, 'clearTimeout')
    const toastTimers = () => set.mock.calls.flatMap(([, delay], i) => (delay === 50 ? [set.mock.results[i]?.value as number] : []))
    await user.click(assign)
    await waitFor(() => expect(toastTimers()).not.toHaveLength(0))
    view.unmount()

    for (const id of toastTimers()) expect(clear).toHaveBeenCalledWith(id)
  })
})

describe('useDelayedToast', () => {
  it('clears the text first, then sets it, so an identical message is announced again', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useDelayedToast())
    act(() => result.current[1]('Saved.'))
    expect(result.current[0]).toBe('')
    act(() => vi.advanceTimersByTime(50))
    expect(result.current[0]).toBe('Saved.')
    act(() => result.current[1]('Saved.'))
    expect(result.current[0]).toBe('')
    act(() => vi.advanceTimersByTime(50))
    expect(result.current[0]).toBe('Saved.')
  })

  it('leaves no timer behind after unmount, including for a notify that arrives late', () => {
    vi.useFakeTimers()
    const { result, unmount } = renderHook(() => useDelayedToast())
    const notify = result.current[1]
    act(() => notify('Saved.'))
    expect(vi.getTimerCount()).toBe(1)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
    notify('Late.')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('still works under StrictMode, which mounts, unmounts and remounts the effect', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useDelayedToast(), { reactStrictMode: true })
    act(() => result.current[1]('Saved.'))
    act(() => vi.advanceTimersByTime(50))
    expect(result.current[0]).toBe('Saved.')
  })
})
