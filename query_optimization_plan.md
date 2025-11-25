# Builder Dashboard Query Inventory & Optimization Plan
_Date: September 25, 2025_

## Request Inventory (web → server)

### Companion selection & editing flows
| Trigger | Client source | Method & path | FastAPI handler | SQL / repository work | Notes |
| --- | --- | --- | --- | --- | --- |
| App shell mount; sidebar render; onboarding guard | `useCompanions` in `web/src/hooks/useCompanions.ts` and consumers (`sidebar.tsx`, `companion-controls.tsx`, `first-time-user-handler.tsx`, analytics) | `GET /api/companions` | `get_companions` in `server/app/routers/api.py` | `CompanionRepository.get_companions_by_user` joins `companions` + `companion_versions` to pull name + last_updated | Shared queryKey but invoked by 4 components; runs once but invalidated often by mutations/logical `refetch` loops. |
| Selecting a companion (or app bootstrap default selection) | `useCompanion` in `companion-controls.tsx` & `conversation-simulator.tsx` | `GET /api/companions/{id}` | `get_companion` in `api.py` | `CompanionRepository.get_companion_by_id` → 2 queries (`companions`, latest `companion_versions`) + JSON parsing | `companion-controls` immediately calls `refetch()` on id change, forcing a second identical request per switch. |
| Persisting edits | `useUpdateCompanion` / `useUpdateCompanionMeta` | `PUT /api/companions/{id}` | `update_companion` in `api.py` | `CompanionRepository.update_companion` (writes new version) | Invalidates whole companions list + detail. |
| Auto-create default | `useCreateDefaultCompanion` | `POST /api/users/me/default-companion` | (router not shown in snippet; handled in `api.py`) | Creates default config + companion row | Fires when builder has no companions; triggers list refetch. |
| Memory tab initial load | `useMemories(selectedCompanionId, { limit: 500, ... })` inside `companion-controls.tsx` | `GET /api/companions/{id}/memories?limit=500` | `list_memories` in `server/app/routers/memories.py` | `MemoryRepository.list_memories` joining `memories` ↔ `messages` ordered, limited 500 | Executes every companion switch; fetches heavy payload even if tab not active. |
| Core memory mutations | `useCreate/Update/DeleteMemory` | `POST /api/companions/{id}/memories`, `PUT/DELETE /api/memories/{memoryId}` | `create_memory` / `update_memory` / `delete_memory` in `memories.py` | Inserts or dispatches modal jobs; `update/delete` re-hit `memories` table | Each invalidates memories + stats; optimistic updates followed by refetch. |

### Conversation simulator (voice & text)
| Trigger | Client source | Method & path | FastAPI handler | SQL / repository work | Notes |
| Simulator mount or companion switch | `fetchLatestCompanionConversation` in `conversation-simulator.tsx` | `GET /conversations/by-companion/{id}/latest` (+ optional query params) | `get_latest_conversation_for_companion_endpoint` in `server/app/routers/conversations.py` | `get_latest_conversation_for_companion` selects latest conversation, **then** `get_conversation_messages` loads full message history to count rows | Client often makes **two** sequential requests (exact builder id then prefix) and effect re-runs whenever `currentConversationId` changes, multiplying calls. |
| Building latest conversation list fallback | same as above | second `GET` with `external_user_prefix=builder-` | same | same | Doubles load when exact id has no conversation. |
| Loading messages on conversation change | `useConversationMessages.loadConversation` | `GET /conversations/{conversationId}/messages` | `get_conversation_messages_endpoint` | `get_conversation_messages` returns all rows ordered ASC | Called on each conversation ID change and via manual `refreshMessages()` when switching to text (causing duplicate fetch). |
| Sending text message (non-stream) | `sendMessageToConversation` | `POST /conversations/{conversationId}/messages` | `send_text_message` | Inserts message (via `add_message_returning`) then orchestrates LLM response; may trigger memory ingest | Returns user + assistant message. |
| Streaming text message | `sendMessageToConversationStream` | `POST /conversations/{conversationId}/messages/stream` (SSE) | Same handler, streaming branch | Persists message, streams deltas | SSE response. |
| Switching to text mode without conversation | `ensureConversationExists` | `POST /conversations/` | `create_conversation_session` | `create_conversation_for_companion` inserts conversation | Called whenever conversationState is `idle`; also invoked after session check. |
| Voice session start | `useWebSocketSession.startSession` | `POST /sessions/` | `create_session` in `server/app/routers/sessions.py` | Issues DB call via `create_conversation_for_companion_version` or similar to seed conversation mapping | Returns `ws_url`; also registers conversation ID for session lookup. |
| Resolving session → conversation | `setConversationFromSession` / `ensureConversationExists` | `GET /conversations/by-session/{sessionId}` | `get_conversation_by_session_id` | `get_conversation_id` (cache) fallback to `get_conversation_by_session` query | Hit after every voice session completes. |

### Share panel & public preview helpers
| Trigger | Client source | Method & path | FastAPI handler | SQL / repository work | Notes |
| Share panel open | `useCompanionShare` | `GET /api/companions/{id}/share` | `get_companion_share` (router not shown; in `companion_shares.py`) | `ShareRepository.get_share_for_companion` | `refetchOnMount: 'always'` & `staleTime:0` => new request on every open/switch. |
| Share analytics poll | `useCompanionShareAnalytics` | `GET /api/companions/{id}/share/analytics` | `get_companion_share_analytics` | Aggregates conversation metrics from analytics tables | Polls every 30s while panel open. |
| Publish toggle | `useUpdateCompanionShare` | `POST /api/companions/{id}/share` | `update_companion_share` | Upserts share row | Invalidates share + analytics queries. |
| Disable share | `useDisableCompanionShare` | `POST /api/companions/{id}/share/disable` | `disable_companion_share` | Marks share inactive | Invalidates caches. |

### User/session bootstrap
| Trigger | Client source | Method & path | FastAPI handler | SQL / repository work | Notes |
| Authenticated user fetch | `useUser` | `GET /api/me` | `get_current_user_profile` | pulls from auth dependency (cached) | Runs once per session; 5 min `staleTime`. |
| Voice session voice mapping (not on builder) | `useWebSocketSession` (legacy) | `GET /sessions/voice-mappings` | `get_voice_mappings` | static | Only when voice config UI requires. |

## Diagnosing Excess Query Volume

1. **Companion config duplication** – `companion-controls.tsx` triggers `refetch()` inside an effect on every `selectedCompanionId` change even though React Query already refetches because the query key (`['companions', scope, id]`) changes. Result: two `GET /api/companions/{id}` calls per switch.
2. **Conversation hydrate loop** – the hydrate effect in `conversation-simulator.tsx` depends on `currentConversationId` and calls `fetchLatestCompanionConversation()` on every update. Each call issues up to two fetches, and the FastAPI handler loads entire message history just to count rows.
3. **Text mode refresh duplication** – `refreshMessages()` manually calls `loadConversation()` immediately after switching to text, but the `useEffect` watching `currentConversationId` already invoked `loadConversation()`. This doubles `GET /conversations/{id}/messages` in quick succession.
4. **Heavy default memory payload** – `useMemories(selectedCompanionId, { limit: 500, ... })` fires on every companion switch even when the Memory tab is hidden, selecting up to 500 rows with a join to `messages`.
5. **Fallback query chaining** – `fetchLatestCompanionConversation()` performs serial exact + prefix requests even though the SQL function can handle both filters in a single query (when both query params provided).
6. **Token fetch churn** – every fetch path awaits `getToken()` (Clerk) even when called back-to-back (e.g., two latest-conversation requests) causing additional async work.

## Optimization Opportunities

### FastAPI / API design
1. **Expose a “builder summary” endpoint** returning `{ companion, memories_summary, latest_conversation_meta, share_status }` so the dashboard loads in one roundtrip rather than stitching 3–4 endpoints. This could live at `GET /api/builder/companions/{id}/snapshot` and reuse existing repositories.
2. **Add query switches to `/conversations/by-companion/{id}/latest`** so clients can request `include_messages=false` (skip `get_conversation_messages`) and optionally embed message count via `c.message_count`. Eliminates one full-table scan per switch.
3. **Support combined user ID filters** (exact + prefix) server-side; if both query params supplied, a single SQL query already handles OR logic – document this and drop client-side fallback request.
4. **Allow optional inclusion of memories metadata with companion config** (e.g., counts, last updated) to avoid fetching full lists when only high-level state is needed.
5. **Introduce batched updates** for companion config + share metadata to reduce invalidation churn (e.g., transactionally updating config and share snapshot in one call).

### SQL / persistence layer
1. **Stop counting messages by loading entire history** in `get_latest_conversation_for_companion_endpoint`; rely on `conversations.message_count` (already maintained) or a lightweight aggregate (`SELECT message_count FROM conversations`).
2. **Add covering indexes** for frequent filters:
   - `(companion_id, external_user_id)` or `(companion_id, started_at DESC)` on `conversations` to accelerate latest lookups.
   - `(companion_id, created_at DESC)` on `memories` to match limit 500 query.
3. **Persist builder “last conversation” mapping** in a dedicated table keyed by `(user_id, companion_id)` so UI can look up the latest conversation without scanning `conversations`.
4. **Audit `MemoryRepository.list_memories` join** – consider eager materialization of `content` to avoid `LEFT JOIN messages` unless `message_id` present; add projection guard to skip join when `message_id IS NULL`.
5. **Evaluate background jobs triggered by `update_memory`**: the API currently dispatches modal jobs even for simple commentary edits. For builder panel we could offer a synchronous lightweight path when embeddings are unchanged.

### React components & hooks
1. **Remove manual `refetch()`** in `companion-controls.tsx` (`lines 256–262`) and rely on React Query’s automatic fetch on key change.
2. **Gate heavy hooks behind tab visibility**: wrap `useMemories` in a conditional so it only runs when the Memory tab is active; consider smaller default `limit` with pagination or `prefetchQuery` when tab opens.
3. **Restructure hydrate effect dependencies**: the effect in `conversation-simulator.tsx` (`lines 197–239`) should not depend on `currentConversationId`; this stops cascade refetches. Cache the builder conversation ID in state/localStorage and only re-run on companion/user change.
4. **Collapse sequential latest-conversation requests**: pass both `external_user_id` and `external_user_prefix` in a single call, or better, rely on server-provided `lastConversationId` persisted in `builderUser` helpers.
5. **Deduplicate text-mode refresh**: remove the explicit `refreshMessages()` call triggered after `setMode('text')` (around lines 320–340) because the `useEffect` on `currentConversationId` already loads messages.
6. **Memoize token acquisition**: wrap `getToken` calls in a helper that caches the promise for the current tick to avoid requesting two tokens for back-to-back fetches triggered by the same event loop cycle.
7. **Use React Query mutations to invalidate targeted keys** instead of blanket `invalidateQueries({ queryKey: ['companions', userScope] })` after every metadata change; consider optimistic updates on detail query only.
8. **Co-locate selection logic**: currently both `CompanionControls` and `FirstTimeUserHandler` auto-select companions. Move selection resolution to a single provider effect to avoid redundant `setSelectedCompanionId` churn and resulting re-fetch loops.

## Suggested Implementation Order
1. **Quick wins (1–2 days)**
   1. Drop redundant `refetch()` in companion controls; narrow hydrate effect deps; remove manual text refresh.
   2. Adjust `fetchLatestCompanionConversation()` to issue a single request and memoize tokens.
   3. Skip eager `useMemories` unless Memory tab active.
2. **Backend tweaks (next sprint)**
   1. Update `/conversations/by-companion/{id}/latest` to return lightweight metadata (no message fetch) and expose message count directly.
   2. Add supporting indexes + optional persisted mapping for builder conversations.
3. **Medium projects (follow-up)**
   1. Design & ship the aggregated builder snapshot endpoint.
   2. Revisit memory APIs (lazy joins, cheap updates) and consider background caching for share analytics.

## Validation Checklist
- Monitor total REST requests in browser devtools while cycling companions; expect ~50% reduction after front-end fixes.
- Add unit/integration tests for new API contracts (e.g., builder snapshot) in `server/tests` and update React Query mocks.
- Ensure Clerk token reuse does not break expiry by scoping cache to a single render tick (clear on next microtask).
- Benchmark `/conversations/by-companion/{id}/latest` before/after to confirm latency drops (no full message scan).
