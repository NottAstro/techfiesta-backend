import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useNavigate } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
vi.mock('../pages/dashboard/Cards', async () => (await import('../pages/dashboard/cardsStub')).stubCards)
import { App } from '../App'
import { AuthProvider } from '../auth/AuthProvider'
import { installFetch } from '../test/fetchMock'
import { fakeAccount } from '../test/fixtures'

function Go() {
  const navigate = useNavigate()
  return (
    <button type="button" onClick={() => navigate('/nowhere')}>
      go elsewhere
    </button>
  )
}

async function open() {
  installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount() } } })
  const user = userEvent.setup()
  render(
    <MemoryRouter initialEntries={['/']}>
      <AuthProvider>
        <App />
        <Go />
      </AuthProvider>
    </MemoryRouter>,
  )
  const menu = await screen.findByRole('button', { name: 'Menu' })
  return { user, menu }
}

describe('navigation drawer', () => {
  it('Escape closes it and returns focus to the Menu button', async () => {
    const { user, menu } = await open()
    await user.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    // Tab into the drawer first, so focus is on a nav link and not already on Menu.
    for (let i = 0; i < 5 && document.activeElement !== screen.getByRole('link', { name: 'Home' }); i += 1) await user.tab()
    expect(screen.getByRole('link', { name: 'Home' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(menu).toHaveFocus()
  })

  it('Escape is left to an open dialog and to anything that already handled it', async () => {
    const { user, menu } = await open()
    await user.click(menu)
    const handled = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    handled.preventDefault()
    document.dispatchEvent(handled)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    const dialog = document.createElement('dialog')
    dialog.setAttribute('open', '')
    const inside = document.createElement('button')
    dialog.append(inside)
    document.body.append(dialog)
    inside.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    dialog.remove()
    await user.keyboard('{Escape}')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
  })

  it('Escape does nothing while it is closed', async () => {
    const { user, menu } = await open()
    const heading = screen.getByRole('heading', { name: 'Home' })
    await user.keyboard('{Escape}')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(heading).toHaveFocus()
  })

  it('a route change closes it, even one the nav links did not cause', async () => {
    const { user, menu } = await open()
    await user.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    await user.click(screen.getByRole('button', { name: 'go elsewhere' }))
    await waitFor(() => expect(menu).toHaveAttribute('aria-expanded', 'false'))
  })

  it('choosing a link closes it', async () => {
    const { user, menu } = await open()
    await user.click(menu)
    await user.click(screen.getByRole('link', { name: 'Home' }))
    await waitFor(() => expect(menu).toHaveAttribute('aria-expanded', 'false'))
  })
})
