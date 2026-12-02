# 0001 Arrival time is the server receipt time

**Context.** Arrivals come from RFID readers, phones, QR scans, SMS and Messenger. Device and phone
clocks can be wrong or changed on purpose to gain time.

**Options.** (a) Trust the device timestamp; (b) use the server's receipt time and keep device times
as metadata for validation.

**Decision.** (b). `transaction_time(db)` stamps every arrival. Queued scans (gateway, ESP32, phone)
keep their order, and scan-first QR claims record the time the claim reaches the server.

**Consequences.** Cheating by clock changes is not possible. The server must be reachable and
awake on race day; a sleeping host or a cold start can stamp birds late (see 0007). Revisit only
with signed, trusted hardware clocks.
