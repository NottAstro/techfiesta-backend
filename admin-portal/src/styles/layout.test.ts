// Layout regressions found in the Phase 3 real-browser check (2026-12-09, Chrome at 1024px): jsdom cannot
// measure layout, so these assert the CSS rules that keep wide content inside the viewport.
import shellCss from '../components/AppShell.module.css?raw'
import tableCss from '../components/DataTable.module.css?raw'
import baseCss from './base.css?raw'

describe('touch targets', () => {
  // Found at 360px in the slice 4.1 browser check: the Settings section links were 21px tall.
  it('gives standalone links and table-cell links the 44px minimum height (slice 4.3 browser check)', () => {
    expect(baseCss).toMatch(/\.tap-link\s*\{[^}]*min-height:\s*var\(--tap-min\)/)
    expect(tableCss).toMatch(/\.table td a\s*\{[^}]*min-height:\s*var\(--tap-min\)/)
  })

  it('gives disclosure toggles (summary) the 44px minimum height (slice 4.7a browser check)', () => {
    expect(baseCss).toMatch(/(^|\n)summary\s*\{[^}]*min-height:\s*var\(--tap-min\)/)
  })

  it('gives the inline section links the 44px minimum height', () => {
    expect(baseCss).toMatch(/\.inline-item a\s*\{[^}]*min-height:\s*var\(--tap-min\)/)
  })
})

describe('wide content never widens the page', () => {
  it('lets the main grid track shrink below its content (minmax(0, 1fr), min-width: 0)', () => {
    expect(shellCss).toMatch(/grid-template-columns:\s*15rem\s+minmax\(0,\s*1fr\)/)
    expect(shellCss).toMatch(/\.main\s*\{[^}]*min-width:\s*0/)
  })

  it('lets long unbreakable table values wrap', () => {
    expect(tableCss).toMatch(/^\.table td\s*\{[^}]*overflow-wrap:\s*anywhere/m)
    // Headers keep normal word breaking: the rule applies to td only.
    expect(tableCss).not.toMatch(/\.table th[^{]*\{[^}]*overflow-wrap/)
  })
})

describe('slice 4.2a screens on a phone', () => {
  it('lets keyword chips wrap and keeps a stored image inside the viewport', () => {
    expect(baseCss).toMatch(/\.chip-list\s*\{[^}]*flex-wrap:\s*wrap/)
    expect(baseCss).toMatch(/\.content-preview\s*\{[^}]*max-width:\s*100%/)
  })
})

describe('slice 4.3 screens on a phone', () => {
  it('lets the lifecycle stepper wrap instead of scrolling sideways', () => {
    expect(baseCss).toMatch(/\.stepper\s*\{[^}]*flex-wrap:\s*wrap/)
  })
  it('lets fieldsets shrink below their content (a form never widens the page)', () => {
    expect(baseCss).toMatch(/^fieldset\s*\{[^}]*min-width:\s*0/m)
  })
})
