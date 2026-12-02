# 0002 One FastAPI app, no separate services

**Context.** One club, hundreds of birds per race, one developer working with AI.

**Options.** (a) Microservices with a message queue; (b) one app split into routers by area, one
PostgreSQL database.

**Decision.** (b). Edge clients (gateway, ESP32, phone app) queue and retry on their side, so the
server does not need its own queue.

**Consequences.** Simple to run, test and deploy. Revisit when several clubs race at the same
time or a single area needs to scale on its own.
