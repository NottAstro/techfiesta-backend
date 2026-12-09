import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { installFetch } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { ManualEntry, MANUAL_MAX_LENGTH, validateManualValue } from './ManualEntry'
import { ScanOrEnter } from './ScanOrEnter'

interface FakeTrack {
  stop: ReturnType<typeof vi.fn>
}

function fakeStream() {
  const tracks: FakeTrack[] = [{ stop: vi.fn() }, { stop: vi.fn() }]
  return { stream: { getTracks: () => tracks } as unknown as MediaStream, tracks }
}

interface Env {
  secure?: boolean
  detectorAvailable?: boolean
  getUserMedia?: ReturnType<typeof vi.fn> | undefined
  detect?: ReturnType<typeof vi.fn>
}

const constructed: unknown[] = []

/** Describe the browser: secure context, BarcodeDetector, getUserMedia. */
function installBrowser({ secure = true, detectorAvailable = true, getUserMedia, detect = vi.fn().mockResolvedValue([]) }: Env = {}) {
  Object.defineProperty(window, 'isSecureContext', { value: secure, configurable: true })
  if (detectorAvailable) {
    vi.stubGlobal(
      'BarcodeDetector',
      class {
        constructor(options?: unknown) {
          constructed.push(options)
        }
        detect = detect
      },
    )
  }
  Object.defineProperty(navigator, 'mediaDevices', { value: getUserMedia ? { getUserMedia } : undefined, configurable: true })
  return { detect }
}

function setVisibility(state: 'hidden' | 'visible') {
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true })
  document.dispatchEvent(new Event('visibilitychange'))
}

beforeEach(() => {
  constructed.length = 0
  HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined)
})
afterEach(() => {
  Reflect.deleteProperty(document, 'visibilityState')
  Reflect.deleteProperty(navigator, 'mediaDevices')
  Reflect.deleteProperty(window, 'isSecureContext')
})

const manual = async (user: ReturnType<typeof userEvent.setup>, text: string) => {
  await user.type(screen.getByLabelText('SAP ID or Unique User ID'), text)
  await user.click(screen.getByRole('button', { name: 'Use this ID' }))
}

describe('manual entry is always available', () => {
  const cases: Array<[string, Env, RegExp]> = [
    ['no BarcodeDetector', { detectorAvailable: false, getUserMedia: vi.fn() }, /not available in this browser/],
    ['no getUserMedia', { getUserMedia: undefined }, /not available in this browser/],
    ['an insecure context', { secure: false, getUserMedia: vi.fn() }, /secure \(HTTPS\)/],
  ]
  it.each(cases)('%s: a message, no camera button, and typing still works', async (_name, env, message) => {
    installBrowser(env)
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={onValue} />)
    expect(screen.getByText(message)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Scan with camera' })).not.toBeInTheDocument()
    await manual(user, '  70012345678  ')
    expect(onValue).toHaveBeenCalledExactlyOnceWith('70012345678', 'manual')
  })

  it.each([
    ['NotAllowedError', /permission was denied/],
    ['PermissionDeniedError', /permission was denied/],
    ['OverconstrainedError', /No camera was found/],
    ['SecurityError', /permission was denied/],
    ['NotFoundError', /No camera was found/],
    ['AbortError', /could not be started/],
  ])('%s shows a clear message and typing still works', async (name, message) => {
    installBrowser({ getUserMedia: vi.fn().mockRejectedValue(new DOMException('x', name)) })
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={onValue} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Scan with camera' })).toBeInTheDocument() // can try again
    await manual(user, 'TF26-FAKE-0001')
    expect(onValue).toHaveBeenCalledExactlyOnceWith('TF26-FAKE-0001', 'manual')
  })
})

describe('the camera needs a user gesture', () => {
  it('does not call getUserMedia on mount; only the button does, with the rear camera and QR only', async () => {
    const { stream } = fakeStream()
    const getUserMedia = vi.fn().mockResolvedValue(stream)
    installBrowser({ getUserMedia })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    await new Promise((r) => setTimeout(r, 50))
    expect(getUserMedia).not.toHaveBeenCalled()
    expect(constructed).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    expect(getUserMedia).toHaveBeenCalledTimes(1)
    expect(getUserMedia).toHaveBeenCalledWith({ video: { facingMode: 'environment' }, audio: false })
    await waitFor(() => expect(constructed).toEqual([{ formats: ['qr_code'] }]))
  })
})

describe('tracks are stopped', () => {
  async function scanning() {
    const { stream, tracks } = fakeStream()
    const { detect } = installBrowser({ getUserMedia: vi.fn().mockResolvedValue(stream) })
    const onValue = vi.fn()
    const user = userEvent.setup()
    const view = render(<ScanOrEnter onValue={onValue} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    await screen.findByLabelText('Camera view')
    return { tracks, detect, onValue, user, view }
  }
  const allStopped = (tracks: FakeTrack[]) => tracks.every((t) => t.stop.mock.calls.length === 1)

  it('on unmount', async () => {
    const { tracks, view } = await scanning()
    expect(tracks.some((t) => t.stop.mock.calls.length > 0)).toBe(false)
    view.unmount()
    expect(allStopped(tracks)).toBe(true)
  })

  it('when the page becomes hidden, and says why', async () => {
    const { tracks } = await scanning()
    setVisibility('hidden')
    await waitFor(() => expect(allStopped(tracks)).toBe(true))
    expect(await screen.findByText(/stopped because the page was hidden/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Scan with camera' })).toBeInTheDocument()
  })

  it('when the user presses Stop camera', async () => {
    const { tracks, user } = await scanning()
    await user.click(screen.getByRole('button', { name: 'Stop camera' }))
    expect(allStopped(tracks)).toBe(true)
  })

  it('after a successful read, which calls onValue exactly once with the raw string', async () => {
    const { tracks, detect, onValue } = await scanning()
    detect.mockResolvedValue([{ rawValue: ' raw\u0007payload ' }]) // handed on untouched: payload rules are Phase 4
    await waitFor(() => expect(onValue).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 600)) // the loop must not fire again
    expect(onValue).toHaveBeenCalledExactlyOnceWith(' raw\u0007payload ', 'camera')
    expect(allStopped(tracks)).toBe(true)
    expect(screen.queryByLabelText('Camera view')).not.toBeInTheDocument()
  })

  it('immediately when the user left while the permission prompt was open', async () => {
    const { stream, tracks } = fakeStream()
    let grant: (s: MediaStream) => void = () => undefined
    installBrowser({ getUserMedia: vi.fn(() => new Promise<MediaStream>((resolve) => (grant = resolve))) })
    const user = userEvent.setup()
    const view = render(<ScanOrEnter onValue={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    view.unmount()
    grant(stream)
    await waitFor(() => expect(allStopped(tracks)).toBe(true))
  })

  it('never reads a frame into storage or the network', async () => {
    const fetchStub = vi.fn()
    vi.stubGlobal('fetch', fetchStub)
    const { detect, onValue } = await scanning()
    detect.mockResolvedValue([{ rawValue: 'x' }])
    await waitFor(() => expect(onValue).toHaveBeenCalled())
    expect(fetchStub).not.toHaveBeenCalled()
  })
})

describe('focus stays put (one persistent toggle button)', () => {
  it('on Scan, Stop and a successful read', async () => {
    const { stream } = fakeStream()
    const { detect } = installBrowser({ getUserMedia: vi.fn().mockResolvedValue(stream) })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    const toggle = screen.getByRole('button', { name: 'Scan with camera' })
    await user.click(toggle)
    await screen.findByLabelText('Camera view')
    expect(toggle).toHaveTextContent('Stop camera')
    expect(toggle).toBeInTheDocument()
    expect(toggle).toHaveFocus()
    await user.click(toggle)
    expect(toggle).toHaveTextContent('Scan with camera')
    expect(toggle).toHaveFocus()
    await user.click(toggle)
    await screen.findByLabelText('Camera view')
    detect.mockResolvedValue([{ rawValue: 'code' }])
    await waitFor(() => expect(screen.queryByLabelText('Camera view')).not.toBeInTheDocument())
    expect(toggle).toBeInTheDocument()
    expect(toggle).toHaveFocus()
  })

  it('announces progress through the one status region', async () => {
    const { stream } = fakeStream()
    let grant: (s: MediaStream) => void = () => undefined
    installBrowser({ getUserMedia: vi.fn(() => new Promise<MediaStream>((resolve) => (grant = resolve))) })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    expect(screen.getByText('Starting the camera…')).toHaveAttribute('role', 'status')
    grant(stream)
    expect(await screen.findByText('Camera on. Point it at the QR code.')).toHaveAttribute('role', 'status')
  })
})

describe('edge cases', () => {
  it('a camera that drops mid-scan stops everything and says so', async () => {
    const { stream, tracks } = fakeStream()
    installBrowser({ getUserMedia: vi.fn().mockResolvedValue(stream) })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    await screen.findByLabelText('Camera view')
    ;(tracks[0] as unknown as MediaStreamTrack).onended?.(new Event('ended'))
    expect(await screen.findByText(/stopped unexpectedly/)).toBeInTheDocument()
    expect(tracks.every((t) => t.stop.mock.calls.length === 1)).toBe(true)
    expect(screen.queryByLabelText('Camera view')).not.toBeInTheDocument()
  })

  it('hidden while the permission prompt is pending: the late stream is released, not used', async () => {
    const { stream, tracks } = fakeStream()
    let grant: (s: MediaStream) => void = () => undefined
    installBrowser({ getUserMedia: vi.fn(() => new Promise<MediaStream>((resolve) => (grant = resolve))) })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    setVisibility('hidden')
    grant(stream)
    await waitFor(() => expect(tracks.every((t) => t.stop.mock.calls.length === 1)).toBe(true))
    expect(await screen.findByText(/stopped because the page was hidden/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Camera view')).not.toBeInTheDocument()
  })

  it('a second press while starting cancels instead of opening a second camera', async () => {
    const { stream, tracks } = fakeStream()
    let grant: (s: MediaStream) => void = () => undefined
    const getUserMedia = vi.fn(() => new Promise<MediaStream>((resolve) => (grant = resolve)))
    installBrowser({ getUserMedia })
    const user = userEvent.setup()
    render(<ScanOrEnter onValue={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    await user.click(screen.getByRole('button', { name: 'Stop camera' }))
    grant(stream)
    await waitFor(() => expect(tracks.every((t) => t.stop.mock.calls.length === 1)).toBe(true))
    expect(getUserMedia).toHaveBeenCalledTimes(1)
    expect(screen.queryByLabelText('Camera view')).not.toBeInTheDocument()
  })

  it('works under StrictMode (effects run twice): one camera, one read, tracks stopped on unmount', async () => {
    const { stream, tracks } = fakeStream()
    const getUserMedia = vi.fn().mockResolvedValue(stream)
    const { detect } = installBrowser({ getUserMedia })
    const onValue = vi.fn()
    const user = userEvent.setup()
    const view = render(
      <StrictMode>
        <ScanOrEnter onValue={onValue} />
      </StrictMode>,
    )
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    await screen.findByLabelText('Camera view')
    expect(getUserMedia).toHaveBeenCalledTimes(1)
    detect.mockResolvedValue([{ rawValue: 'code' }])
    await waitFor(() => expect(onValue).toHaveBeenCalled())
    expect(onValue).toHaveBeenCalledExactlyOnceWith('code', 'camera')
    detect.mockResolvedValue([])
    await user.click(screen.getByRole('button', { name: 'Scan with camera' }))
    await screen.findByLabelText('Camera view')
    view.unmount()
    expect(tracks.every((t) => t.stop.mock.calls.length >= 1)).toBe(true)
  })
})

describe('heading level', () => {
  it('the sub-heading follows the headingLevel prop', () => {
    installBrowser({ detectorAvailable: false })
    render(<ScanOrEnter onValue={vi.fn()} headingLevel={3} />)
    expect(screen.getByRole('heading', { name: 'Or scan a QR code', level: 3 })).toBeInTheDocument()
  })
})

describe('manual input validation', () => {
  it.each([
    ['  abc  ', 'abc'],
    ['TF26-FAKE-0001', 'TF26-FAKE-0001'],
    ['x'.repeat(MANUAL_MAX_LENGTH), 'x'.repeat(MANUAL_MAX_LENGTH)],
  ])('accepts %j after trimming', (raw, value) => {
    expect(validateManualValue(raw)).toEqual({ ok: true, value })
  })
  it.each(['', '   ', 'x'.repeat(MANUAL_MAX_LENGTH + 1), 'a\u0000b', 'a\u0007b', 'a\u001bb', 'a\u007fb', 'a\u0085b', 'a\tb'])('refuses %j', (raw) => {
    expect(validateManualValue(raw).ok).toBe(false)
  })

  it('shows the message on the field and does not call onValue for control characters', async () => {
    const onValue = vi.fn()
    render(<ManualEntry onValue={onValue} />)
    fireEvent.change(screen.getByLabelText('SAP ID or Unique User ID'), { target: { value: 'ab\u0007cd' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use this ID' }))
    expect(screen.getByLabelText('SAP ID or Unique User ID')).toHaveAccessibleDescription('Remove the characters that are not allowed.')
    expect(screen.getByLabelText('SAP ID or Unique User ID')).toHaveFocus()
    expect(onValue).not.toHaveBeenCalled()
  })

  it('refuses an empty value and clears the field after a good one', async () => {
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<ManualEntry onValue={onValue} />)
    await user.click(screen.getByRole('button', { name: 'Use this ID' }))
    expect(screen.getByLabelText('SAP ID or Unique User ID')).toHaveAccessibleDescription('Enter an ID.')
    await manual(user, 'abc')
    expect(onValue).toHaveBeenCalledExactlyOnceWith('abc', 'manual')
    expect(screen.getByLabelText('SAP ID or Unique User ID')).toHaveValue('')
  })
})

describe('dev-only demo route', () => {
  it('is reachable in development builds and shows what was entered as text', async () => {
    installBrowser({ detectorAvailable: false })
    installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount() } } })
    const user = userEvent.setup()
    renderApp('/dev/scan')
    expect(await screen.findByRole('heading', { name: 'Scan or enter (demo)' })).toBeInTheDocument()
    await manual(user, '<b>1</b>')
    expect(screen.getByText('<b>1</b>', { selector: 'li' })).toBeInTheDocument()
  })
})
