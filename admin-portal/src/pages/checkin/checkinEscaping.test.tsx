// AT-SEC-04: a script tag held as data is rendered by an admin view as text, never as markup.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CardView } from './Checkin'

const SCRIPT = '<script>window.__xss = true</script>'
const IMAGE = '<img src=x onerror="window.__xss = true">'

describe('check-in card escaping (AT-SEC-04)', () => {
  it('shows hostile names as text and creates no element from them', () => {
    const { container } = render(
      <CardView
        card={{
          name: SCRIPT,
          unique_user_id: 'TF26-00000001',
          event: { ref: 'EV-1', title: IMAGE },
          registration: { ref: 'RG-00000000', state: 'CONFIRMED' },
          account_flag: null,
          team: { name: SCRIPT, members: [{ name: IMAGE, unique_user_id: null }] },
          attendance: null,
        }}
      />,
    )
    expect(screen.getByText(SCRIPT)).toBeTruthy()
    expect(screen.getByText(IMAGE)).toBeTruthy()
    expect(container.querySelector('script, img')).toBeNull()
  })
})
