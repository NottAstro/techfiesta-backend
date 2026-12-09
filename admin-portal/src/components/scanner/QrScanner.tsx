import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

export type ScannerSupport = 'ok' | 'insecure' | 'unsupported'

/** Camera scanning needs a secure context, getUserMedia and the native BarcodeDetector (A-7). */
export function scannerSupport(): ScannerSupport {
  if (!window.isSecureContext) return 'insecure'
  if (!('BarcodeDetector' in window) || typeof navigator.mediaDevices?.getUserMedia !== 'function') return 'unsupported'
  return 'ok'
}

const SCAN_INTERVAL_MS = 250

function failureMessage(error: unknown): string {
  const name = error instanceof DOMException || error instanceof Error ? error.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    return 'Camera permission was denied. Allow the camera in your browser settings, or enter the ID instead.'
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') {
    return 'No camera was found on this device. Enter the ID instead.'
  }
  return 'The camera could not be started. Enter the ID instead.'
}

type Phase = 'idle' | 'starting' | 'scanning'

/** Camera QR reader. The camera starts only when the user presses the button. Every track is stopped on
 *  unmount, when the page is hidden, when the user stops it and after a successful read. Frames are only
 *  ever passed to the detector: never drawn to a canvas, stored or uploaded. Hands the raw string to
 *  `onValue` once per read. */
export function QrScanner({ onValue }: { onValue: (raw: string, source: 'camera') => void }) {
  const support = scannerSupport()
  const [phase, setPhase] = useState<Phase>('idle')
  const [message, setMessage] = useState('')
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const timerRef = useRef<number | undefined>(undefined)
  const sessionRef = useRef(0) // bumped on every stop, so a late async step of an old session does nothing
  const onValueRef = useRef(onValue)
  useLayoutEffect(() => {
    onValueRef.current = onValue
  }, [onValue])

  const stop = useCallback(() => {
    sessionRef.current += 1
    window.clearTimeout(timerRef.current)
    const stream = streamRef.current
    streamRef.current = null
    if (stream !== null) {
      for (const track of stream.getTracks()) {
        track.onended = null
        track.stop()
      }
    }
    if (videoRef.current !== null) videoRef.current.srcObject = null
  }, [])

  useEffect(() => {
    const onHidden = () => {
      if (document.visibilityState !== 'hidden' || streamRef.current === null) return
      stop()
      setPhase('idle')
      setMessage('The camera stopped because the page was hidden. Press the button to scan again.')
    }
    document.addEventListener('visibilitychange', onHidden)
    return () => {
      document.removeEventListener('visibilitychange', onHidden)
      stop()
    }
  }, [stop])

  async function start() {
    if (phase !== 'idle' || scannerSupport() !== 'ok') return
    stop() // a fresh session id
    const session = sessionRef.current
    setMessage('Starting the camera…')
    setPhase('starting')
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
    } catch (error) {
      if (session !== sessionRef.current) return
      setPhase('idle')
      setMessage(failureMessage(error))
      return
    }
    if (session !== sessionRef.current || document.visibilityState === 'hidden') {
      // Stopped, unmounted or hidden while the permission prompt was open: release the camera at once.
      if (session === sessionRef.current) {
        setPhase('idle')
        setMessage('The camera stopped because the page was hidden. Press the button to scan again.')
      }
      for (const track of stream.getTracks()) track.stop()
      return
    }
    streamRef.current = stream
    // The camera can be taken away mid-scan (unplugged, claimed by another app): stop and say so.
    for (const track of stream.getTracks()) {
      track.onended = () => {
        if (session !== sessionRef.current) return
        stop()
        setPhase('idle')
        setMessage('The camera stopped unexpectedly. Press the button to scan again, or enter the ID.')
      }
    }
    setMessage('Camera on. Point it at the QR code.')
    setPhase('scanning')
  }

  // Once the <video> exists (phase 'scanning'), attach the stream and run the detect loop.
  useEffect(() => {
    if (phase !== 'scanning') return
    const video = videoRef.current
    const stream = streamRef.current
    if (video === null || stream === null) return
    const session = sessionRef.current
    let cancelled = false
    let detector: BarcodeDetector
    try {
      detector = new BarcodeDetector({ formats: ['qr_code'] })
    } catch {
      stop()
      setPhase('idle')
      setMessage('QR scanning is not available in this browser. Enter the ID instead.')
      return
    }
    video.srcObject = stream
    void Promise.resolve(video.play?.()).catch(() => undefined)

    const tick = async () => {
      if (cancelled || session !== sessionRef.current) return
      try {
        const codes = await detector.detect(video)
        if (cancelled || session !== sessionRef.current) return
        const raw = codes.find((c) => c.rawValue !== '')?.rawValue
        if (raw !== undefined) {
          stop()
          setPhase('idle')
          setMessage('Code read.')
          onValueRef.current(raw, 'camera')
          return
        }
      } catch {
        /* the video may not have a frame yet: try again */
      }
      if (!cancelled && session === sessionRef.current) timerRef.current = window.setTimeout(() => void tick(), SCAN_INTERVAL_MS)
    }
    void tick()
    return () => {
      cancelled = true
    }
  }, [phase, stop])

  if (support === 'insecure') {
    return <p role="status">Camera scanning needs a secure (HTTPS) connection. Enter the ID instead.</p>
  }
  if (support === 'unsupported') {
    return <p role="status">Camera scanning is not available in this browser. Enter the ID instead.</p>
  }
  // One persistent toggle button: it is never unmounted while the scanner changes state, so keyboard focus
  // stays on it through Scan, Stop and a successful read. The status region is always present as well.
  return (
    <div>
      <button
        type="button"
        className="button-secondary"
        onClick={() => {
          if (phase === 'idle') void start()
          else {
            stop()
            setPhase('idle')
            setMessage('')
          }
        }}
      >
        {phase === 'idle' ? 'Scan with camera' : 'Stop camera'}
      </button>
      <p role="status">{message}</p>
      {phase === 'scanning' && <video ref={videoRef} playsInline muted aria-label="Camera view" className="scanner-video" />}
    </div>
  )
}
