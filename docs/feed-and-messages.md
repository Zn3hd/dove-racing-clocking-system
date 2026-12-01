# Race feed and messages

## Race feed

Every race has a feed on the admin **Live race** page, the member **Race day**
page and the guest **QR clocking** page (for the race of the guest's entry).

- **Who can read and post**: the race club's officials, members and guests.
- **Automatic notices**: *Registration is open*, *Race started by …*, *Schedule
  changed by … Reason: …*, *Clocking closed* and *Winner: ring · owner · speed
  (provisional)*. The closed and winner notices are posted when the race closes,
  including at the scheduled end.
- **Moderation**: club administrators can **Hide** a comment with a reason. Hidden
  comments disappear for members and guests; administrators still see them with
  the reason. Every hide is logged.
- Posts are plain text (up to 1,000 characters), limited to 10 per minute per
  account, and refresh every 10 seconds. Comments never affect timing or results.

## Messages

Private one-to-one messages between people who share a club: officials, members
and guests.

- Tap the **chat button at the lower right** (a red badge shows unread messages). Search or choose a
  person, then write. On phones the chat fills the screen; on computers it opens in the corner
  and Enter sends (Shift+Enter for a new line).
- Messages show *Sent* or *Seen*. Opening a conversation marks it read.
- Only the two people in a conversation can read it. Club officials cannot read
  other people's messages.
- Up to 2,000 characters, 20 messages per minute per account; the list refreshes
  every 5 seconds while the chat is open and every 15 seconds otherwise.

## API

- `GET /races/{id}/feed`, `POST /races/{id}/feed` `{body}`,
  `POST /races/{id}/feed/{post_id}/hide` `{reason}` (club administrators).
- `GET /messages/contacts`, `GET /messages/unread`,
  `GET /messages/with/{user_id}`, `POST /messages/with/{user_id}` `{body}`.

Migration: `021_feed_messages.sql`.
