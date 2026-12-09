import { PageHeading } from '../components/PageHeading'
import { ROLE_LABELS } from '../auth/roleLabels'
import { useAuth } from '../auth/AuthProvider'

export function Home() {
  const { account } = useAuth()
  if (account === null) return null
  return (
    <>
      <PageHeading>Home</PageHeading>
      <p>{account.name}</p>
      <p>Role: {ROLE_LABELS[account.role]}</p>
    </>
  )
}
