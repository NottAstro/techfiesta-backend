import { render } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { App } from '../App'
import { AuthProvider } from '../auth/AuthProvider'

export function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname + location.search}</output>
}

export function renderApp(initial: string) {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <AuthProvider>
        <App />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  )
}
