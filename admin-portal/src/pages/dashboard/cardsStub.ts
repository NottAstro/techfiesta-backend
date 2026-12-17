// Test helper: existing shell and navigation tests land on Home but are not about the dashboard. They stub the
// cards out so those tests need not mock the dashboard's requests (the dashboard has its own tests).
const none = () => null
export const stubCards = {
  FestivalCard: none,
  EventsCard: none,
  ContentCard: none,
  PeopleCard: none,
  CoinsCard: none,
  ActivityCard: none,
  ModulesCard: none,
  AnalyticsGroups: none,
  ScopedCard: none,
}
