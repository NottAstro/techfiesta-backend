import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// Slice 4.6e plan section 11: the camera path. The shared scanner is replaced by a stub that hands one camera
// value to the desk; the value goes to `scan`, and no trace of it stays in the page afterwards.

const PAYLOAD = 'R1.EV-AAAAAAA1.SECRETTOKEN0000000000000A:SIGNATURE'

vi.mock('../../components/scanner/ScanOrEnter', () => ({
  ScanOrEnter: ({ onValue }: { onValue: (value: string, source: 'camera') => void }) => (
    <button type="button" onClick={() => onValue(PAYLOAD, 'camera')}>
      Simulate camera
    </button>
  ),
}))

describe('the camera path', () => {
  it('a camera value is scanned at once, the result is shown, and the payload is nowhere in the page', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('VOLUNTEER'),
      'GET /api/staff/checkin/events': { json: { ok: true, results: [{ event_id: 7, ref: 'EV-AAAAAAA1', title: 'Hack Night', state: 'LIVE' }] } },
      'POST /api/staff/checkin/scan': {
        json: {
          ok: true,
          outcome: 'CHECKED_IN',
          reason: null,
          card: { name: 'Pia Participant', unique_user_id: 'TF26-00000007', event: { ref: 'EV-AAAAAAA1', title: 'Hack Night' }, registration: { ref: 'RG-AAAAAAA2', state: 'CHECKED_IN' }, account_flag: null, team: null, attendance: null },
        },
      },
    })
    const user = userEvent.setup()
    renderApp('/checkin')
    await user.click(await screen.findByRole('button', { name: 'Simulate camera' }))
    expect(await screen.findByRole('heading', { name: 'Checked in' })).toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/scan'))?.body).toEqual({ event_id: 7, payload: PAYLOAD })
    expect(document.body.innerHTML).not.toContain('SECRETTOKEN')
    expect(window.sessionStorage.length).toBe(0)
    expect(window.localStorage.length).toBe(0)
  })
})
