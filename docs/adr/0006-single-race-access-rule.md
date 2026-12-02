# 0006 One race access rule

**Context.** The rule "who may follow this race" was written three times (feed, map, member
standings). They drifted, and members without an entry could not see their club's races.

**Decision.** `club_access.race_viewer_role` is the only implementation. Callers choose
`guests=` (feed allows guests; map and standings do not) and `published_only=` (standings hide
drafts). `tests/test_race_access.py` holds the role-by-endpoint table.

**Consequences.** A change to who can see races is made once and tested once. New race views
must call this helper instead of writing their own query.
