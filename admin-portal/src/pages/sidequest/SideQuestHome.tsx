import { Link } from 'react-router'
import { can } from '../../auth/capabilities'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'

// Slice 4.8a: the SideQuest landing page, with the screens the signed-in role may open. The server decides every
// request (FR-RBAC-3); a link is only a convenience.

export function SideQuestHome() {
  return (
    <NavGate path="/sidequest">
      {(role) => (
        <>
          <PageHeading>SideQuest</PageHeading>
          <ul>
            {can(role, 'OPERATE_LAB') && <li><Link to="/sidequest/desk">Lab desk</Link></li>}
            {can(role, 'CONFIGURE_SIDEQUEST') && <li><Link to="/sidequest/setup">SideQuest setup</Link></li>}
            {can(role, 'APPROVE_SIDEQUEST_LIMITS') && <li><Link to="/sidequest/approvals">Limit approvals</Link></li>}
            {can(role, 'UPLOAD_RESULTS') && <li><Link to="/sidequest/results/upload">Upload results</Link></li>}
            {can(role, 'VIEW_RESULT_FILES') && <li><Link to="/sidequest/results">Result files</Link></li>}
            {can(role, 'BIND_RESULT_ROWS') && <li><Link to="/sidequest/results/unmatched">Unmatched rows</Link></li>}
            {can(role, 'RECORD_RETROSPECTIVE_ATTEMPT') && <li><Link to="/sidequest/retrospective">Retrospective entry</Link></li>}
            {can(role, 'REVIEW_ATTEMPTS') && <li><Link to="/sidequest/review">Review queue</Link></li>}
            {can(role, 'REVIEW_ATTEMPTS') && <li><Link to="/sidequest/flags/unresolved">Unresolved flags</Link></li>}
            {can(role, 'ADJUST_COINS') && <li><Link to="/sidequest/reversals-due">Reversals due</Link></li>}
            {can(role, 'VIEW_SIDEQUEST_BOARDS') && <li><Link to="/sidequest/leaderboards">Leaderboards</Link></li>}
            {can(role, 'SETTLE_SIDEQUEST_DAY') && <li><Link to="/sidequest/leaderboards/settlement">Day settlement</Link></li>}
            {can(role, 'CONFIGURE_LEADERBOARD_REWARDS') && <li><Link to="/sidequest/leaderboards/config">Configure leaderboard prizes</Link></li>}
            {can(role, 'AUTHOR_MYSTERY_QUEST') && <li><Link to="/sidequest/mystery">Mystery Quest configuration</Link></li>}
            {can(role, 'MANAGE_CHALLENGE_POOLS') && <li><Link to="/sidequest/challenges">Challenge pools</Link></li>}
            {can(role, 'VIEW_CHALLENGE_ASSIGNMENTS') && <li><Link to="/sidequest/challenge-assignments">Challenge assignments</Link></li>}
            {can(role, 'VERIFY_CHALLENGES') && <li><Link to="/sidequest/challenge-review">Challenge evidence review</Link></li>}
            {can(role, 'VERIFY_MYSTERY_COMPLETION') && <li><Link to="/sidequest/mystery/verify">Mystery Quest verify</Link></li>}
          </ul>
        </>
      )}
    </NavGate>
  )
}
