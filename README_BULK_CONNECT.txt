README_BULK_CONNECT.txt
================================================================================
POST /api/v1/Accounts/{account_id}/Calls/bulk-connect
High-volume single-call initiation API
================================================================================

PURPOSE
-------
Initiate one outbound call per request, designed for hundreds/thousands of
concurrent client requests. Protects:

  1) CPS (calls per second) via Redis token bucket
  2) Concurrent trunk channel capacity from MariaDB: convoxccs_trunks.channels

This is a SEPARATE flow from:
  - POST /api/v1/Accounts/{account_id}/Calls/connect
  - POST /api/v1/Accounts/{account_id}/MultipleCalls/connect

Do not confuse this API with MultipleCalls/connect (multi-number fan-out).


ENDPOINT
--------
Method : POST
Path   : /api/v1/Accounts/{account_id}/Calls/bulk-connect

Example (this server):
  https://aibot.deepijatel.in/api/v1/Accounts/convox/Calls/bulk-connect
  http://localhost:8002/api/v1/Accounts/convox/Calls/bulk-connect


AUTHENTICATION
--------------
Uses LOCAL client login JWT only (NOT ConVox/CPaaS org SSO).

Step 1 — Login:
  POST /api/v1/auth/login
  Body:
    {
      "client_id": "convox",
      "password": "convox"
    }

  Response includes:
    - access_token
    - token_expires_at
    - token_type: Bearer

Step 2 — Call bulk-connect with:
  Authorization: Bearer <access_token>

Rules:
  - Token validated via AuthService.verify_access_token()
  - Path account_id must match authenticated client_id OR client_name
  - Mismatch returns HTTP 403


REQUEST BODY
------------
Compatible with existing CallConnectRequest (including custom_field).

{
  "ClientId": "convox",
  "From": "04065199680",
  "To": "919876543210",
  "WebsocketUrl": "ws://localhost:9180",
  "StatusCallback": "https://example.com/callback",
  "custom_field": {
    "bot_id": "20"
  }
}

Field notes:
  - ClientId     : Client identifier
  - From         : DID / caller number (used to resolve trunk + capacity)
  - To           : Destination number
  - WebsocketUrl : AI / media websocket URL
  - StatusCallback (optional): Status webhook URL
  - custom_field (optional): Preserved and forwarded unchanged to
                             CallService.initiate_call(...). Do not rename.


OPTIONAL HEADERS
----------------
  Authorization: Bearer <access_token>
  Idempotency-Key: <unique-key>
  X-Idempotency-Key: <unique-key>
  X-Request-Id: <unique-key>

Any of Idempotency-Key / X-Idempotency-Key / X-Request-Id can be used for
duplicate protection.


CHANNEL CAPACITY (SOURCE OF TRUTH)
----------------------------------
Capacity comes ONLY from MariaDB:

  Table  : convoxccs_trunks
  Column : channels

Resolution flow:
  payload.From (DID)
    → lookup DID in convoxccs_trunks.did_numbers
    → resolve trunk
    → trunk.channels = total_channel_capacity

Example:
  trunk_id=2, channels=15, did_numbers=["04065199680"], status=active
  From=04065199680 → capacity=15

Notes:
  - Multiple DIDs on one trunk SHARE the same capacity
  - Different trunks have INDEPENDENT capacity
  - Campaigns table is NOT used for capacity
  - Capacity is NOT hardcoded
  - Redis is used for concurrency control only (not for channel config)


REQUEST FLOW
------------
  1. Authenticate local client JWT
  2. Validate request body
  3. Resolve DID → trunk (MariaDB)
  4. Read trunk.channels
  5. CPS check (Redis token bucket)
  6. Atomic channel reserve (Redis Lua)
  7. CallService.initiate_call(custom_field=...)
  8. On success: promote reserved → active (bind call_sid)
  9. On failure: release reservation immediately
 10. On call end: release active slot once (idempotent)


DID / TRUNK VALIDATION ERRORS
-----------------------------
DID not found:
  HTTP 404
  reason = did_not_found

DID found but trunk inactive:
  HTTP 404
  reason = trunk_inactive

Database lookup failure:
  HTTP 503
  reason = database_unavailable


RATE LIMIT (CPS)
----------------
CPS is derived from total trunk channel capacity (convoxccs_trunks.channels),
NOT from active_calls or available_channels.

Formula (default):
  rate_limit_cps = max(1, total_channel_capacity / 20)

Examples:
  100 channels  -> 5 CPS
  1000 channels -> 50 CPS
  (500 active + 500 free still uses 1000 for CPS, not 500)

Config (environment):
  BULK_CALL_CPS_CHANNELS_DIVISOR   default 20
  BULK_CALL_CPS_MIN                default 1
  BULK_CALL_CPS_BUCKET_KEY         default bulk:cps:trunk (per-trunk: bulk:cps:trunk:{trunk_id})

Uses Redis atomic token-bucket per trunk_id (multi-worker safe).
If Redis unavailable: FAIL CLOSED -> HTTP 503, reason=redis_unavailable
If rate exceeded: HTTP 429, reason=rate_limit_exceeded, retry_after=1

CPS and channel capacity are SEPARATE checks.


ATOMIC CHANNEL RESERVATION (REDIS)
----------------------------------
Invariant (always):
  active_calls + reserved_slots <= trunk.channels

Internal model per trunk_id:
  - reserved slots (setup in progress), with TTL for stale recovery
  - active slots (call setup succeeded)

Config:
  BULK_CALL_RESERVATION_TTL_SEC   default 120

Behavior:
  - Reserve is atomic via Redis Lua scripts
  - No unbounded queue: if no capacity → reject
  - HTTP 503, reason=channel_capacity_exhausted
  - reserved_slots are INTERNAL ONLY (never returned to clients)

Concurrency example:
  channels=15, active=10 → only 5 of 100 simultaneous requests may reserve
  Never allow active + reserved > 15


IDEMPOTENCY
-----------
If Idempotency-Key / X-Request-Id was already used successfully:
  HTTP 409
  reason = duplicate_request

Duplicate requests must not reserve another channel or create another call.


SUCCESS RESPONSE (HTTP 200)
---------------------------
{
  "status_code": "LK001",
  "status": "accepted",
  "reason": "call_processing_started",
  "message": "Call request accepted for processing.",
  "request_id": "...",
  "did": "04065199680",
  "trunk_id": 2,
  "total_channel_capacity": 15,
  "active_calls": 10,
  "available_channels": 4,
  "rate_limit_cps": 50,
  "Calls": { ... CallInfo ... }
}

Important:
  - Does NOT claim "call connected"
  - Uses reason = call_processing_started
  - Does NOT include reserved_slots
  - Rejected requests must NOT return HTTP 200


ERROR RESPONSES (SUMMARY)
-------------------------
HTTP 429  LK106  rate_limit_exceeded        (+ retry_after=1)
HTTP 503  LK107  channel_capacity_exhausted
HTTP 404  LK108  did_not_found
HTTP 404  LK108  trunk_inactive
HTTP 503  LK108  database_unavailable
HTTP 409  LK109  duplicate_request
HTTP 500  LK300  call_setup_failed          (reservation released)
HTTP 503  LK300  redis_unavailable
HTTP 403         account_mismatch           (path account_id vs token)


STATUS CODES
------------
LK001  Success — call processing started (accepted)
LK106  Rate limit exceeded
LK107  Channel capacity exhausted
LK108  DID / trunk unavailable
LK109  Duplicate idempotency request
LK300  Server / setup / redis failures (context in reason)


CALL LIFECYCLE / RELEASE
------------------------
On call end, capacity is released via existing path:
  move_live_call_to_call_details → release_by_call_sid (idempotent)

Duplicate call-end must not double-release or corrupt counters.


SAMPLE CURLS (THIS SERVER)
--------------------------
# 1) Login
curl --location 'https://aibot.deepijatel.in/api/v1/auth/login' \
  --header 'Content-Type: application/json' \
  --data '{
    "client_id": "convox",
    "password": "convox"
  }'

# 2) Bulk-connect
TOKEN='<access_token from login>'

curl --location 'https://aibot.deepijatel.in/api/v1/Accounts/convox/Calls/bulk-connect' \
  --header 'Content-Type: application/json' \
  --header "Authorization: Bearer ${TOKEN}" \
  --header "Idempotency-Key: bulk-$(date +%s)" \
  --data '{
    "ClientId": "convox",
    "From": "04065199680",
    "To": "919876543210",
    "WebsocketUrl": "ws://localhost:9180",
    "StatusCallback": "https://example.com/callback",
    "custom_field": {
      "bot_id": "20"
    }
  }'

# Alternate (direct API port):
# http://localhost:8002/api/v1/Accounts/convox/Calls/bulk-connect


CONFIGURATION
-------------
Environment variables:

  BULK_CALL_CPS_CHANNELS_DIVISOR Default: 20  (CPS = channels / divisor)
  BULK_CALL_CPS_MIN              Default: 1
  BULK_CALL_CPS_BUCKET_KEY       Default: bulk:cps:trunk (suffix :{trunk_id})
  BULK_CALL_RESERVATION_TTL_SEC  Default: 120


ARCHITECTURE / FILES
--------------------
  api/routes/call_routes.py
      New route only: /Calls/bulk-connect

  api/dependencies/auth_dependencies.py
      get_authenticated_client() — local JWT only

  services/bulk_call_connect_service.py
      Orchestration: DID resolve, CPS, reserve, initiate, confirm/release

  services/bulk_call_capacity_service.py
      Redis Lua reserve / confirm / release per trunk_id

  repositories/trunk_repository.py
      find_trunk_by_did_any_status(...)

  api/models/response_models.py
      BulkSingleCallConnectResponse (no reserved_slots)

  api/constants/status_codes.py
      LK106 / LK107 / LK108 / LK109

  repositories/db_helper.py
      On successful live→details move: release_by_call_sid (idempotent)

  tests/test_bulk_call_connect.py
  scripts/load_test_bulk_connect.py


LOGGING / METRICS
-----------------
Logged (no Bearer tokens):
  request_id, DID, trunk_id, channels, CPS decision, reservation result,
  call_sid, setup result, release

Metrics counters (also exposed under bulk_connect in /health and /metrics):
  received, accepted, rate_limited, capacity_rejected, invalid,
  setup_failures, calls_initiated, calls_completed, redis_unavailable,
  database_unavailable, did_not_found, trunk_inactive, duplicate_request


TESTING
-------
Unit / concurrency tests:
  source venv/bin/activate
  python -m unittest tests.test_bulk_call_connect -v

Load smoke test:
  export BULK_HOST=https://aibot.deepijatel.in
  export BULK_TOKEN=<token>
  python scripts/load_test_bulk_connect.py --concurrency 100 --total 100


CHECKLIST
---------
[x] /Calls/bulk-connect implemented
[x] /Calls/connect unchanged
[x] /MultipleCalls/connect unchanged
[x] Auth = local client_id/password JWT
[x] Capacity = convoxccs_trunks.channels via From DID
[x] No campaigns capacity
[x] custom_field preserved and forwarded
[x] Redis CPS + atomic reservation, fail-closed
[x] reserved_slots internal only (not in client response)
[x] Call-end release idempotent
[x] Tests include 100-concurrent capacity invariant


NOTES FOR DOCUMENT AUTHORS
--------------------------
- Emphasize: one call per request (not multi-To bulk)
- Emphasize: capacity from trunk.channels via From DID
- Emphasize: local login token, not org SSO
- Emphasize: accepted ≠ connected (call_processing_started)
- Include login + bulk-connect curl samples for the target host
- Document all reason codes and HTTP statuses above
- Do not document reserved_slots as a client-facing field
================================================================================
