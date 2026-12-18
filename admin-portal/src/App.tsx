import { Navigate, Route, Routes, useLocation } from 'react-router'
import { useAuth } from './auth/AuthProvider'
import { normalisePath } from './auth/paths'
import { ROUTES, routeFor } from './auth/routeFor'
import { SETUP_PATH, useScrubbedSetupToken } from './auth/setupToken'
import { safeNext } from './auth/safeNext'
import { AppShell } from './components/AppShell'
import { StaffAccounts } from './pages/accounts/StaffAccounts'
import { AccommodationSettings } from './pages/accommodation/AccommodationSettings'
import { ApplicationDetail } from './pages/accommodation/ApplicationDetail'
import { Applications } from './pages/accommodation/Applications'
import { CashRecords } from './pages/accommodation/CashRecords'
import { EmergencyLookup } from './pages/accommodation/EmergencyLookup'
import { GenderOptions } from './pages/accommodation/GenderOptions'
import { ExternalApprovals } from './pages/approvals/ExternalApprovals'
import { AccommodationHome, HostelRequestsSection } from './pages/accommodation/AccommodationHome'
import { AuditLog } from './pages/audit/AuditLog'
import { EmailLog } from './pages/audit/EmailLog'
import { CoinRequests } from './pages/coins/CoinRequests'
import { CoinExpiry } from './pages/coins/CoinExpiry'
import { Coins } from './pages/coins/Coins'
import { AnnouncementDetail } from './pages/announcements/AnnouncementDetail'
import { CreateAnnouncement, EditAnnouncement } from './pages/announcements/AnnouncementForm'
import { Announcements } from './pages/announcements/Announcements'
import { Exports } from './pages/exports/Exports'
import { Closeout } from './pages/reconciliation/Closeout'
import { DataRetention } from './pages/privacy/DataRetention'
import { Reconciliation } from './pages/reconciliation/Reconciliation'
import { RunDetail } from './pages/reconciliation/RunDetail'
import { MarketDetail } from './pages/predictions/MarketDetail'
import { CreateMarket, EditMarket } from './pages/predictions/MarketForm'
import { Predictions } from './pages/predictions/Predictions'
import { SessionBoard } from './pages/sidequest/Board'
import { LabDesk } from './pages/sidequest/LabDesk'
import { LimitApprovals } from './pages/sidequest/LimitApprovals'
import { Retrospective } from './pages/sidequest/Retrospective'
import { ResultFileDetail, ResultFiles } from './pages/sidequest/results/ResultFiles'
import { ResultUpload } from './pages/sidequest/results/ResultUpload'
import { Unmatched } from './pages/sidequest/results/Unmatched'
import { AttemptDetailPage } from './pages/sidequest/review/AttemptDetailPage'
import { ReversalsDue } from './pages/sidequest/review/ReversalsDue'
import { ReviewQueue } from './pages/sidequest/review/ReviewQueue'
import { UnresolvedFlags } from './pages/sidequest/review/UnresolvedFlags'
import { DaySettlementPage } from './pages/sidequest/leaderboards/DaySettlementPage'
import { LeaderboardConfigPage } from './pages/sidequest/leaderboards/LeaderboardConfigPage'
import { LeaderboardsPage } from './pages/sidequest/leaderboards/LeaderboardsPage'
import { MysteryQuestsPage } from './pages/sidequest/mystery/MysteryQuestsPage'
import { MysteryVerifyPage } from './pages/sidequest/mystery/MysteryVerifyPage'
import { ChallengeAssignmentsPage, ChallengeReviewPage } from './pages/challenges/AssignmentsPage'
import { ChallengePoolsPage } from './pages/challenges/ChallengePoolsPage'
import { Setup } from './pages/sidequest/Setup'
import { SideQuestHome } from './pages/sidequest/SideQuestHome'
import { Inventory } from './pages/inventory/Inventory'
import { Stall } from './pages/stall/Stall'
import { Settlement } from './pages/settlement/Settlement'
import { Vendors } from './pages/vendors/Vendors'
import { Content } from './pages/content/Content'
import { FaqEditor, FaqList } from './pages/content/Faq'
import { SpeakerEditor, SpeakerList } from './pages/content/Speakers'
import { SponsorEditor, SponsorList } from './pages/content/Sponsors'
import { SponsorTiers } from './pages/content/SponsorTiers'
import { EmailTemplateEditor } from './pages/settings/EmailTemplateEditor'
import { EmailTemplates } from './pages/settings/EmailTemplates'
import { ScanDemo } from './pages/dev/ScanDemo'
import { EventRegistrations } from './pages/events/EventRegistrations'
import { EventTeams } from './pages/events/EventTeams'
import { ReviewFlags } from './pages/events/ReviewFlags'
import { EventDetails } from './pages/events/EventDetails'
import { EventLifecycle } from './pages/events/EventLifecycle'
import { EventResults } from './pages/events/EventResults'
import { Events } from './pages/events/Events'
import { EventAttendance } from './pages/events/EventAttendance'
import { Checkin } from './pages/checkin/Checkin'
import { EventSchedule } from './pages/events/EventSchedule'
import { EventStaff } from './pages/events/EventStaff'
import { Exhibits } from './pages/events/Exhibits'
import { PermissionsPage } from './pages/permissions/PermissionsPage'
import { Settings } from './pages/settings/Settings'
import { Campuses, EventCategories } from './pages/settings/Catalog'
import { Festival } from './pages/settings/Festival'
import { FestivalDays } from './pages/settings/FestivalDays'
import { Circulation } from './pages/analytics/Circulation'
import { Funnel } from './pages/analytics/Funnel'
import { Holds } from './pages/analytics/Holds'
import { Indicators } from './pages/analytics/Indicators'
import { Oversight } from './pages/analytics/Oversight'
import { IssuedCoinRecords, RedemptionRecords } from './pages/analytics/Records'
import { RecordList } from './pages/analytics/RecordList'
import { ReportsHome } from './pages/analytics/ReportsHome'
import { CoinManagers, StaffActivity } from './pages/analytics/Staff'
import { Home } from './pages/Home'
import { Login } from './pages/Login'
import { MyActivity } from './pages/MyActivity'
import { ResetPassword } from './pages/public/ResetPassword'
import { SetupPassword } from './pages/public/SetupPassword'
import { ChangePassword } from './pages/restricted/ChangePassword'
import { ForcedReset } from './pages/restricted/ForcedReset'
import { NotFound, NotStaff } from './pages/Simple'

const PUBLIC_PATHS: readonly string[] = [ROUTES.login, SETUP_PATH, '/reset-password']

/** Setup and reset links are reachable signed out, and signed in (where they tell the user to sign out first,
 *  OD-37). */

export function App() {
  const { status, account, retryBoot } = useAuth()
  const location = useLocation()
  const setup = useScrubbedSetupToken()
  const publicRoutes = [
    <Route key="login" path={ROUTES.login} element={<Login />} />,
    <Route key="setup" path={SETUP_PATH} element={<SetupPassword token={setup.token} clearToken={setup.clear} />} />,
    <Route key="reset" path="/reset-password" element={<ResetPassword />} />,
  ]

  if (status === 'loading') {
    return (
      <main>
        <p role="status">Loading…</p>
      </main>
    )
  }

  if (status === 'error') {
    return (
      <main>
        <h1>Cannot reach the server</h1>
        <p role="alert">The portal could not check your session. Check your connection and try again.</p>
        <button type="button" onClick={retryBoot}>
          Retry
        </button>
      </main>
    )
  }

  if (account === null) {
    if (PUBLIC_PATHS.includes(normalisePath(location.pathname))) return <Routes>{publicRoutes}</Routes>
    const wanted = safeNext(location.pathname + location.search)
    const to = wanted ? `${ROUTES.login}?next=${encodeURIComponent(wanted)}` : ROUTES.login
    return <Navigate to={to} replace />
  }

  // Signed in: the account state decides the one place the user may be (plan section 7).
  const dest = routeFor(account)
  return (
    <Routes>
      {publicRoutes}
      {dest === ROUTES.changePassword && <Route path={ROUTES.changePassword} element={<ChangePassword />} />}
      {dest === ROUTES.forcedReset && <Route path={ROUTES.forcedReset} element={<ForcedReset />} />}
      {dest === ROUTES.notStaff && <Route path={ROUTES.notStaff} element={<NotStaff />} />}
      {dest === ROUTES.home && (
        <Route element={<AppShell />}>
          <Route path={ROUTES.home} element={<Home />} />
          <Route path="/my-activity" element={<MyActivity />} />
          <Route path="/events" element={<Events />} />
          <Route path="/events/exhibits" element={<Exhibits />} />
          <Route path="/events/:id" element={<EventDetails />} />
          <Route path="/events/:id/schedule" element={<EventSchedule />} />
          <Route path="/events/:id/lifecycle" element={<EventLifecycle />} />
          <Route path="/events/:id/staff" element={<EventStaff />} />
          <Route path="/events/:id/registrations" element={<EventRegistrations />} />
          <Route path="/events/:id/teams" element={<EventTeams />} />
          <Route path="/registrations/review-flags" element={<ReviewFlags />} />
          <Route path="/events/:id/attendance" element={<EventAttendance />} />
          <Route path="/events/:id/results" element={<EventResults />} />
          <Route path="/checkin" element={<Checkin />} />
          <Route path="/content" element={<Content />} />
          <Route path="/content/sponsor-tiers" element={<SponsorTiers />} />
          <Route path="/content/sponsors" element={<SponsorList />} />
          <Route path="/content/sponsors/:id" element={<SponsorEditor />} />
          <Route path="/content/speakers" element={<SpeakerList />} />
          <Route path="/content/speakers/:id" element={<SpeakerEditor />} />
          <Route path="/content/faq" element={<FaqList />} />
          <Route path="/content/faq/:id" element={<FaqEditor />} />
          <Route path="/accounts" element={<StaffAccounts />} />
          <Route path="/approvals" element={<ExternalApprovals />} />
          <Route path="/accommodation" element={<AccommodationHome />} />
          <Route path="/accommodation/requests" element={<HostelRequestsSection />} />
          <Route path="/accommodation/applications" element={<Applications />} />
          <Route path="/accommodation/applications/:ref" element={<ApplicationDetail />} />
          <Route path="/accommodation/cash" element={<CashRecords />} />
          <Route path="/accommodation/settings" element={<AccommodationSettings />} />
          <Route path="/accommodation/gender-options" element={<GenderOptions />} />
          <Route path="/accommodation/welfare" element={<EmergencyLookup />} />
          <Route path="/coins" element={<Coins />} />
          <Route path="/coins/requests" element={<CoinRequests />} />
          <Route path="/coins/expiry" element={<CoinExpiry />} />
          <Route path="/announcements" element={<Announcements />} />
          <Route path="/announcements/new" element={<CreateAnnouncement />} />
          <Route path="/announcements/:ref" element={<AnnouncementDetail />} />
          <Route path="/announcements/:ref/edit" element={<EditAnnouncement />} />
          <Route path="/predictions" element={<Predictions />} />
          <Route path="/predictions/new" element={<CreateMarket />} />
          <Route path="/predictions/:ref" element={<MarketDetail />} />
          <Route path="/predictions/:ref/edit" element={<EditMarket />} />
          <Route path="/sidequest" element={<SideQuestHome />} />
          <Route path="/sidequest/desk" element={<LabDesk />} />
          <Route path="/sidequest/board/:ref" element={<SessionBoard />} />
          <Route path="/sidequest/setup" element={<Setup />} />
          <Route path="/sidequest/approvals" element={<LimitApprovals />} />
          <Route path="/sidequest/retrospective" element={<Retrospective />} />
          <Route path="/sidequest/results" element={<ResultFiles />} />
          <Route path="/sidequest/results/upload" element={<ResultUpload />} />
          <Route path="/sidequest/results/unmatched" element={<Unmatched />} />
          <Route path="/sidequest/results/file/:ref" element={<ResultFileDetail />} />
          <Route path="/sidequest/review" element={<ReviewQueue />} />
          <Route path="/sidequest/attempts/:ref" element={<AttemptDetailPage />} />
          <Route path="/sidequest/flags/unresolved" element={<UnresolvedFlags />} />
          <Route path="/sidequest/reversals-due" element={<ReversalsDue />} />
          <Route path="/sidequest/leaderboards" element={<LeaderboardsPage />} />
          <Route path="/sidequest/leaderboards/config" element={<LeaderboardConfigPage />} />
          <Route path="/sidequest/leaderboards/settlement" element={<DaySettlementPage />} />
          <Route path="/sidequest/mystery" element={<MysteryQuestsPage />} />
          <Route path="/sidequest/mystery/verify" element={<MysteryVerifyPage />} />
          <Route path="/sidequest/challenges" element={<ChallengePoolsPage />} />
          <Route path="/sidequest/challenge-assignments" element={<ChallengeAssignmentsPage />} />
          <Route path="/sidequest/challenge-review" element={<ChallengeReviewPage />} />
          <Route path="/stall" element={<Stall />} />
          <Route path="/inventory" element={<Inventory />} />
          <Route path="/vendors" element={<Vendors />} />
          <Route path="/settlement" element={<Settlement />} />
          <Route path="/reconciliation" element={<Reconciliation />} />
          <Route path="/reconciliation/runs/:ref" element={<RunDetail />} />
          <Route path="/closeout" element={<Closeout />} />
          <Route path="/exports" element={<Exports />} />
          <Route path="/data-retention" element={<DataRetention />} />
          <Route path="/permissions" element={<PermissionsPage />} />
          <Route path="/reports" element={<ReportsHome />} />
          <Route path="/reports/funnel" element={<Funnel />} />
          <Route path="/reports/circulation" element={<Circulation />} />
          <Route path="/reports/holds" element={<Holds />} />
          <Route path="/reports/staff" element={<StaffActivity />} />
          <Route path="/reports/coin-managers" element={<CoinManagers />} />
          <Route path="/reports/indicators" element={<Indicators />} />
          <Route path="/reports/oversight" element={<Oversight />} />
          <Route path="/reports/redemptions" element={<RedemptionRecords />} />
          <Route path="/reports/issued-coins" element={<IssuedCoinRecords />} />
          <Route path="/reports/records/:dataset" element={<RecordList />} />
          <Route path="/audit" element={<AuditLog />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/settings/festival" element={<Festival />} />
          <Route path="/settings/festival/days" element={<FestivalDays />} />
          <Route path="/settings/campuses" element={<Campuses />} />
          <Route path="/settings/categories" element={<EventCategories />} />
          <Route path="/settings/email-templates" element={<EmailTemplates />} />
          <Route path="/settings/email-templates/:key" element={<EmailTemplateEditor />} />
          <Route path="/audit/emails" element={<EmailLog />} />
          {import.meta.env.DEV && <Route path="/dev/scan" element={<ScanDemo />} />}
          <Route path="*" element={<NotFound />} />
        </Route>
      )}
      {dest !== ROUTES.home && <Route path="*" element={<Navigate to={dest} replace />} />}
    </Routes>
  )
}
