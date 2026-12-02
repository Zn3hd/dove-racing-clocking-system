# 0005 Official finalization stays disabled

**Context.** Official results need the club's agreed rules for disputes, corrections and sign-off.

**Decision.** `POST /races/{id}/finalize` returns 409 and every response says
`official_result_created: false`. Standings are provisional.

**Consequences.** The system can be used for real races as a provisional clock without becoming
the official record. Revisit when the club approves written finalization rules.
