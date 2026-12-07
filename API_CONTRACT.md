# Voice Office Booking: API Contract for the Frontend

Based on the current `origin/main` (includes PR #78 `/ai/chat` and PR #82 refresh token reuse detection).
The auto-generated schema is always available at `GET /docs` and `GET /openapi.json`;
a client can be generated from `openapi.json`.

## General

| | |
|---|---|
| Base URL (local) | `http://localhost:8000/api/v1` |
| Base URL (Render) | `https://opractica-office-booking-api.onrender.com/api/v1` |
| Format | JSON, `Content-Type: application/json` |
| Office time zone | `Europe/Chisinau` |

### Authorization

Protected endpoints (marked 🔒) require the header:

```
Authorization: Bearer <access_token>
```

- The `access_token` lives for **15 minutes**, the `refresh_token` for **7 days**.
- When the `access_token` expires, any 🔒 endpoint returns `401` with `detail: "token expired"`.
  Then call `POST /auth/refresh`, store the new token pair and repeat the request.
- A refresh token is **single-use** (rotation): after `/auth/refresh` the old one stops working,
  so always save the new one. If an old token is used again, the server treats it as stolen
  and revokes all tokens of that login session (the user has to log in again).
- `401` on a 🔒 endpoint: `code` is `token_expired`, `invalid_token` or `unauthorized` (no header).
- `403` with `code: "user_inactive"`: the user is deactivated.

### Error format

Every error has the same two fields:

```json
{"detail": "Место 7-A01 уже занято на это время.", "code": "seat_already_booked"}
```

- `code` is a stable machine-readable string. Use it for logic and for translated UI messages.
- `detail` is a human-readable text, may change, and for booking rules it is currently in Russian.
  Do not branch on it.

Validation errors (`422`) keep the standard FastAPI list in `detail` and have `code: "validation_error"`:

```json
{"detail": [{"type": "...", "loc": ["body", "email"], "msg": "...", "input": "..."}], "code": "validation_error"}
```

Error codes:

| code | status | when |
|---|---|---|
| `unauthorized` | 401 | no `Authorization` header |
| `token_expired` | 401 | access token expired, call `/auth/refresh` |
| `invalid_token` | 401 | access token is invalid |
| `invalid_credentials` | 401 | wrong email or password |
| `invalid_refresh_token` | 401 | refresh token unknown, expired, used or user deactivated |
| `user_inactive` | 403 | user is deactivated |
| `email_taken` | 409 | email already registered |
| `validation_error` | 422 | invalid request body or parameters (`detail` is a list) |
| `invalid_time_range` | 422 | end is not later than start |
| `booking_in_past` | 422 | booking starts in the past |
| `booking_spans_days` | 422 | booking does not start and end on the same day |
| `office_closed_weekend` | 422 | Saturday or Sunday |
| `outside_office_hours` | 422 | outside 09:00–19:00 office time |
| `booking_too_long` | 422 | longer than the maximum duration |
| `booking_too_short` | 422 | shorter than the minimum duration |
| `user_booking_overlap` | 422 | the user already has an overlapping booking |
| `booking_rule_violated` | 422 | any other booking rule (fallback) |
| `seat_not_found` | 409 | seat does not exist or is inactive |
| `seat_already_booked` | 409 | seat is booked for this time |
| `booking_not_found` | 404 | booking does not exist or belongs to someone else |
| `booking_already_cancelled` | 404 | booking is already cancelled |
| `not_found` | 404 | unknown URL |
| `ai_busy` | 429 | AI model rate limit |
| `ai_unavailable` | 503 | AI assistant is unavailable |
| `database_unavailable` | 503 | database is unavailable |

Other statuses without a specific code get a generic one (`bad_request`, `forbidden`,
`method_not_allowed`, `conflict`, `too_many_requests`, `service_unavailable`, or `error`).

### Dates and time

- Send dates in ISO 8601 **with a time zone**: `2026-11-10T09:00:00+02:00` or with `Z`.
- In `GET /seats/availability` a time without a zone is treated as office time (`Europe/Chisinau`).
- In `POST /bookings` the server does not apply the office zone to a time without a zone
  (unlike `/seats/availability`); the result for such a time was not verified. Always include the offset.
- Responses contain ISO 8601 dates with a zone. Convert to office time on the client for display.

### CORS

CORS is enabled. The allowed origins come from the `CORS_ORIGINS` setting of the backend
(comma-separated, default `http://localhost:5173`), and `CORS_ORIGIN_REGEX` can allow preview deploys.
A browser request from any other origin is blocked, so the frontend origin (for example the Vercel domain)
must be added to `CORS_ORIGINS` on the server. Tell the backend which origins you need.

---

## Health

### `GET /health/live`
Checks that the process is alive. No auth.
- **200** `{"status": "ok"}`

### `GET /health`
Checks the process and the database. No auth.
- **200** `{"status": "ok"}`
- **503** `{"detail": "database unavailable", "code": "database_unavailable"}`

---

## Auth

### `POST /auth/register`
Registration. No auth. Tokens are **not** issued on registration; call `/auth/login` afterwards.

Request:
```json
{"email": "user@example.com", "password": "string", "full_name": "Ivan Petrov"}
```
| field | type | notes |
|---|---|---|
| `email` | string (email) | lowercased by the server |
| `password` | string | no complexity rules on the server |
| `full_name` | string | |

Responses:
- **201** `User`
- **409** `{"detail": "email is already in use", "code": "email_taken"}`
- **422** invalid email or fields

### `POST /auth/login`
Log in. No auth.

Request: `{"email": "user@example.com", "password": "string"}`

Responses:
- **200** `Tokens`
- **401** `{"detail": "invalid email or password", "code": "invalid_credentials"}`
- **403** `{"detail": "user is not active", "code": "user_inactive"}`
- **422**

### `POST /auth/refresh`
Exchange a refresh token for a new token pair. No Authorization header.

Request: `{"refresh_token": "string"}`

Responses:
- **200** `Tokens` (new pair; the old refresh token no longer works)
- **401** `{"detail": "invalid refresh token", "code": "invalid_refresh_token"}`: the token is unknown, expired, already used,
  or the user is deactivated. The user must log in again.
- **422**

### `POST /auth/logout`
Log out: revokes the given refresh token. No Authorization header.

Request: `{"refresh_token": "string"}`

Responses:
- **204** no body. Always, even if the token is unknown or already revoked.
- **422**

### 🔒 `GET /auth/me`
The current user.
- **200** `User`
- **401**, **403** (see "Authorization")

---

## Seats

### `GET /seats`
List of active seats. No auth.

Query (all optional):
| parameter | type | |
|---|---|---|
| `floor` | int | filter by floor |
| `zone` | string | filter by zone |

- **200** `Seat[]` (order is not guaranteed)

### `GET /seats/availability`
Status of every active seat for a time interval. No auth. Use it to colour the SVG map.

Query (required):
| parameter | type | |
|---|---|---|
| `starts_at` | datetime | start (no zone = office time) |
| `ends_at` | datetime | end, must be later than `starts_at` |

Example: `/seats/availability?starts_at=2026-11-10T09:00:00%2B02:00&ends_at=2026-11-10T10:00:00%2B02:00`
(a `+` in a URL must be encoded as `%2B`).

- **200** `SeatAvailability[]`, ordered by `id`:
  ```json
  [{"id": 1, "label": "A1", "status": "free"}, {"id": 2, "label": "A2", "status": "booked"}]
  ```
- **422** `starts_at` is not earlier than `ends_at` (`code`: `invalid_time_range`)
  or the parameters are missing (`code`: `validation_error`)

A seat is "booked" if it has a `confirmed` booking overlapping the interval.
Back-to-back bookings (9–10 and 10–11) do not overlap. Cancelled bookings do not block a seat.

---

## Bookings

### 🔒 `POST /bookings`
Create a booking for the current user. A confirmation email is sent to the user
(a failed email does not affect the response).

Request:
```json
{
  "seat_id": 1,
  "starts_at": "2026-11-10T09:00:00+02:00",
  "ends_at": "2026-11-10T10:00:00+02:00",
  "source": "manual"
}
```
| field | type | notes |
|---|---|---|
| `seat_id` | int | id from `/seats` |
| `starts_at`, `ends_at` | datetime **with zone** | |
| `source` | string, default `"manual"` | where the booking came from. The AI agent uses `"ai"`. Send `"manual"` from the map |

Responses:
- **201** `Booking`
- **422** a booking rule is broken. `detail` is a string (currently in Russian). The rules:
  - the end must be later than the start;
  - the start must not be in the past (a 2-minute tolerance);
  - the booking must start and end on the same day;
  - the office is closed on Saturday and Sunday;
  - it must be inside office hours, 09:00–19:00 office time (configurable on the server);
  - maximum duration 10 hours, minimum 15 minutes (configurable on the server);
  - the user must not already have a confirmed booking that overlaps this time.

  Standard validation errors (wrong types, missing fields) also return 422, but with `detail` as a list
  (`code: "validation_error"`). Use `code` to tell them apart.
- **409** `code`: `seat_not_found` (the seat does not exist or is inactive) or `seat_already_booked`.
- **401**, **403**

Rules are checked first (422), seat availability afterwards (409).

### 🔒 `GET /bookings/me`
My confirmed bookings that have not ended yet, ordered by `starts_at` ascending.
Cancelled and past bookings are not returned.
- **200** `Booking[]`
- **401**, **403**

### 🔒 `PATCH /bookings/{booking_id}/cancel`
Cancel your own booking. No request body. A cancellation email is sent to the user.

Responses:
- **200** `Booking` (with `status: "cancelled"`)
- **404** `code`: `booking_not_found` or `booking_already_cancelled`: the booking does not exist, belongs to someone else
  (the response is intentionally identical), or is already cancelled. Cancelling a past booking is not blocked
- **401**, **403**, **422** (`booking_id` is not a number)

---

## Meeting rooms

The paths, parameters and response fields follow the Meeting Room Reservation API guide,
so they are camelCase here, unlike the rest of the API.

### `GET /meeting/getMeetingRoomsWithStatusByOfficeId`
Every active meeting room of an office with its status for a time interval. No auth.

Query (required, same for both availability endpoints):
| parameter | type | |
|---|---|---|
| `officeId` | int | office id |
| `fromDate` | datetime | start (no zone = office time) |
| `toDate` | datetime | end, must be later than `fromDate` |

Example: `/meeting/getMeetingRoomsWithStatusByOfficeId?officeId=1&fromDate=2026-11-16T09:00:00Z&toDate=2026-11-16T09:30:00Z`

- **200** `MeetingRoomWithStatus[]`, ordered by `roomId`. An unknown office returns `[]`.
- **422** `fromDate` is not earlier than `toDate` (`code`: `invalid_time_range`)
  or the parameters are missing (`code`: `validation_error`)

A room is busy if it has a `confirmed` booking overlapping the interval. Back-to-back bookings do not overlap.

### `GET /meeting/getBusyMeetingRoomsByOfficeId`
Ids of the office's rooms that are busy in the interval. Same query and errors as above. No auth.
- **200** `int[]`, for example `[10301, 10304]`. `[]` means every room is free.

### 🔒 `POST /meeting/bookings`
Book a meeting room for the current user. No email is sent.

Request:
```json
{"room_id": 10301, "starts_at": "2026-11-16T09:00:00Z", "ends_at": "2026-11-16T09:30:00Z"}
```
- **201** `MeetingRoomBooking`
- **422** a booking rule is broken: the same rules as for seats in `POST /bookings`, except the overlap
  with the user's own bookings, which is not checked for rooms
- **409** `code`: `room_not_found` (the room does not exist or is inactive) or `room_already_booked`
- **401**, **403**

### 🔒 `GET /meeting/bookings/me`
Confirmed meeting room bookings that have not ended yet, ordered by `starts_at` ascending:
the ones the user booked and the ones they are invited to as an attendee.
- **200** `MeetingRoomBooking[]`, each with `organizer` (`{id, email, full_name}`). When the organizer
  is someone else, the user is invited: only the organizer can cancel the meeting or check in
- **401**, **403**

### 🔒 `PATCH /meeting/bookings/{booking_id}/cancel`
Cancel your own meeting room booking. No request body.
- **200** `MeetingRoomBooking` (with `status: "cancelled"`)
- **404** `code`: `booking_not_found` or `booking_already_cancelled`
- **401**, **403**, **422** (`booking_id` is not a number)

---

## AI chat

### 🔒 `POST /ai/chat`
Send a text message to the assistant. The agent searches for seats, books and cancels
on behalf of the current user and answers in the language of the message (ru, ro, en).
Requests that are not about booking are declined.
For meeting rooms the agent takes the number of people and the needed equipment (for example TV, Whiteboard)
and offers only free rooms with enough seats and all of that equipment. Neither is saved in the booking.

Request:
```json
{"text": "Book me a seat by the window tomorrow from 10 to 12", "session_id": null}
```
| field | type | |
|---|---|---|
| `text` | string, 1–2000 characters | |
| `session_id` | string, up to 64, optional | omit in the first message. In following messages send the value from the previous response so the agent remembers the dialog |
| `language` | `ru`, `ro` or `en`, optional | language of the user's message, for example from voice recognition. If omitted, the assistant detects it from the text |

Responses:
- **200**
  ```json
  {"answer": "Booked seat A3 on 2026-11-10 10:00–12:00, booking no. 15.", "session_id": "9f1c...", "language": "en"}
  ```
- **401**, **403**
- **422** empty text, text too long, or invalid `session_id`
- **429** `code: "ai_busy"`: model rate limit
- **503** `code: "ai_unavailable"`

Important:
- `language` is the language of the dialog (`ru`, `ro`, `en`): pass it to `POST /ai/speak`.
- The answer is plain text only, with no structured data. After a booking made through the agent,
  refresh the map and the bookings list with separate requests (`/seats/availability`, `/bookings/me`).
- Dialog history is kept in server memory: after a server restart the context is lost;
  the `session_id` stays accepted, but the agent starts without history.
- A response can take several seconds, show a loading indicator.
- Clarification options and the "manual input" flag are not implemented yet.

### 🔒 `POST /ai/speak`
Reads an assistant answer aloud with Azure Speech.

Request:
```json
{"text": "Gata! Locul 7-A03 este rezervat.", "language": "ro"}
```
`text`: 1–5000 characters. `language`: `ru`, `ro` or `en`, take it from the `/ai/chat` response.
Markdown is removed; a text longer than the server limit (1000 characters by default)
is read up to the last sentence that fits.

Response **200**: `audio/mpeg` (MP3), header `Content-Language`.
Errors: **401**, **422** `tts_empty` (nothing to read) or invalid body, **429** `tts_busy`
(rate limit or monthly quota), **503** `tts_unavailable` (no key or Azure failed): the chat keeps working without sound.

---

## Voice

### 🔒 `POST /voice/transcribe`
`multipart/form-data`:

| Field | Type | Description |
|---|---|---|
| `file` | file | recording: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav or webm, up to 4 MB and 60 seconds |
| `language` | `ru`, `ro`, `en` or `auto` (default) | send the language of the site: speech is recognized in it. `auto` lets the server choose between the three languages |

Speech is recognized by Azure Speech in the given language. Groq Whisper is only the reserve:
- when Azure fails (no key, wrong key, 429, 5xx, timeout, network), Whisper recognizes the recording;
- when Azure is not sure of its text, Whisper hears it again, and its text is taken only if
  Whisper itself is sure; otherwise Azure's text stays.

When Azure hears only noise or no speech, the answer is **422** `transcription_invalid`
(ask the user to say it again); Whisper is not asked.

A user may send up to 20 recordings a minute. The length is read from WAV, Ogg, FLAC and
WebM files; for MP3 and MP4 only the size limit applies.

Response **201**:
```json
{
  "record_id": 12,
  "expires_at": "2026-12-05T10:00:00Z",
  "transcription": "Vreau un loc lângă fereastră",
  "language": "ro",
  "attributes": {"near_window": true},
  "needs_clarification": []
}
```
Errors: **413** `audio_too_large` (over 4 MB) or `audio_too_long` (over 60 seconds), **415** `invalid_audio`,
**422** `audio_unprocessable` or `transcription_invalid` (no speech or an unsupported language),
**429** `voice_rate_limited` (over 20 recordings a minute, with a `Retry-After` header) or `voice_busy`
(speech service rate limit), **503** `voice_unavailable`.
The endpoint books nothing: send `transcription` to `POST /ai/chat`, with `language` from this response.

---

## Models

### User
```json
{"id": 1, "email": "user@example.com", "full_name": "Ivan Petrov", "role": "employee", "is_active": true}
```
`role`: string, `"employee"` by default.

### Tokens
```json
{"access_token": "eyJ...", "refresh_token": "Zk3...", "token_type": "bearer"}
```

### Seat
```json
{"id": 1, "label": "A1", "floor": 7, "zone": "window", "is_active": true, "attributes": {"window": true, "quiet": false}}
```
`attributes`: a free-form JSON object. Keys the agent uses: `window`, `quiet`, `monitors`, `dock`.
Zones named in the agent prompt: `window`, `quiet`, `open`, `cozy`.
The actual set is defined by the data in the database. There is no seat map file
(`data/seats.json`, issue #9) and no SVG coordinates yet, so the mapping of `label` or `id`
to SVG elements must be agreed with the backend separately.

### SeatAvailability
```json
{"id": 1, "label": "A1", "status": "free"}
```
`status`: `"free"` | `"booked"`.

### Booking
```json
{
  "id": 15, "user_id": 1, "seat_id": 1,
  "starts_at": "2026-11-10T07:00:00Z", "ends_at": "2026-11-10T08:00:00Z",
  "status": "confirmed", "source": "manual",
  "is_checked_in": false, "created_at": "2026-11-09T12:00:00Z"
}
```
`status`: `"confirmed"` | `"cancelled"`. `source`: `"manual"` | `"ai"`.
`is_checked_in` is currently always `false`; there is no check-in endpoint.

### MeetingRoomWithStatus
```json
{
  "roomId": 10301, "roomEmail": "chili@orange.md", "roomAlias": "Chili",
  "roomCapacity": "8", "roomEquipments": "TV, Whiteboard", "isBusy": true
}
```
`roomAlias` is the name on the frontend map: `Chili`, `Ketchup`, `Boiling Room`, `Cabină 1`, `Cabină 2`.
`roomCapacity` is a **string**: parse it with `parseInt()` before comparing.
`roomEquipments` is a comma-separated string.

### MeetingRoomBooking
```json
{
  "id": 7, "room_id": 10301, "user_id": 1,
  "starts_at": "2026-11-16T09:00:00Z", "ends_at": "2026-11-16T09:30:00Z",
  "status": "confirmed", "created_at": "2026-11-15T12:00:00Z"
}
```
`status`: `"confirmed"` | `"cancelled"`.

---

## Not implemented yet

- Seat filters by attributes and ranking (#21)
- Check-in and booking update endpoints (a `BookingUpdate` schema exists, but no route)
- Seat data and coordinates for the map (#9, #10)

## Typical flow

1. `POST /auth/login` → store `access_token` and `refresh_token`.
2. `GET /seats` → draw the map. `GET /seats/availability?...` → colour it for the chosen interval.
3. `POST /bookings` when the user clicks a free seat → on `409` or `422` with a string `detail`, show it.
4. `GET /bookings/me` → "My bookings"; `PATCH /bookings/{id}/cancel` → cancel.
5. On `401 token expired` → `POST /auth/refresh`, repeat the request. If refresh returns `401` → login screen.
6. Chat or voice input: `POST /ai/chat`, then refresh the map and "My bookings".
