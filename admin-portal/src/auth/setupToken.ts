import { useEffect, useLayoutEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { normalisePath } from './paths'

export const SETUP_PATH = '/setup-password'

/** A-1. Captures `token` from /setup-password?token= during render (a ref write is idempotent, so it is safe
 *  under StrictMode), and removes it from the URL before the browser paints, whatever the auth state is. The
 *  token is kept in memory only and handed to the setup page. It is dropped when the user leaves the route.
 *  The path is matched the way the router matches it: case-insensitive, trailing slash ignored. */
export function useScrubbedSetupToken() {
  const location = useLocation()
  const navigate = useNavigate()
  const ref = useRef('')
  const onSetup = normalisePath(location.pathname) === SETUP_PATH
  if (onSetup) {
    const found = new URLSearchParams(location.search).get('token')
    if (found) ref.current = found
  } else {
    ref.current = ''
  }
  const dirty = onSetup && (location.search !== '' || location.hash !== '')
  // 1. Layout effect (before paint): scrub the real address bar at once. React Router ignores navigate()
  //    until its first effect pass, so the browser URL is cleaned directly here.
  useLayoutEffect(() => {
    if (dirty) window.history.replaceState(window.history.state, '', location.pathname)
  }, [dirty, location.pathname])
  // 2. Effect: bring the router's own location in line.
  useEffect(() => {
    if (dirty) navigate(location.pathname, { replace: true })
  }, [dirty, location.pathname, navigate])
  return {
    token: ref.current,
    clear: () => {
      ref.current = ''
    },
  }
}
