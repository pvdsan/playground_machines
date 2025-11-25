# Modal Services Architecture Guide

## Overview

Emotion Machine uses [Modal.com](https://modal.com) to run **asynchronous background workers** that handle computationally expensive operations outside of the main API request cycle. This architecture ensures the web API remains fast and responsive.

---

## 🏗️ Architecture Overview

```
┌─────────────────┐         ┌──────────────────────┐
│  FastAPI Server │ ──────> │  Modal Cloud Workers │
│  (localhost)    │ spawn   │  (serverless GPU/CPU)│
└─────────────────┘         └──────────────────────┘
         │                            │
         │                            │
         └────────── PostgreSQL ──────┘
              (shared database)
```

**Key Components:**
1. **FastAPI Server** - Spawns async jobs to Modal
2. **Modal Workers** - Process jobs in cloud containers
3. **DbGateway** - Centralized database connection pool
4. **PostgreSQL** - Shared database with pgvector extension

---

## 📦 Deployed Modal Apps

You currently have **5 Modal apps** deployed:

| App Name | Description | Status | Purpose |
|----------|-------------|--------|---------|
| `em-analytics` | Conversation labeling | ✅ Deployed | Classifies conversations by engagement & dependency risk |
| `em-privacy` | PII redaction | ✅ Deployed | Detects and redacts personal information |
| `em-memory` | Memory ingestion | ✅ Deployed | Creates embeddings and stores memories |
| `em-summary` | Conversation summarization | ✅ Deployed | Generates conversation summaries as memories |
| `em-db` | Database gateway | ✅ Deployed | Centralized DB connection pool for all workers |

---

## 🔍 Detailed Service Breakdown

### 1. **em-memory** (Memory Ingestion Worker)

**File:** `server/app/modals/workers/memory_ingest.py`

**Purpose:** Process and store conversation memories with semantic embeddings.

**How it works:**
1. Receives messages from conversations
2. Evaluates importance using OpenAI LLM (gpt-4o-mini)
3. Applies heuristic floors for identity/preferences/goals
4. Filters out low-importance messages (< 0.55 threshold)
5. Generates embeddings via OpenAI (text-embedding-3-small)
6. Stores memories in PostgreSQL with pgvector

**Implementation Status:** ✅ **FULLY IMPLEMENTED**
- Called from: Voice sessions, text chat, streaming chat
- Triggered: After every message (if memory enabled)
- Recent fix: Voice sessions now correctly trigger memory ingestion

**Key Functions:**
- `ingest_memories()` - Main function for creating new memories
- `update_memories()` - Update existing memories
- `_importance_score()` - LLM-based importance evaluation (1-10 scale)
- `_heuristic_floor()` - Pattern-based importance boosting
- `_embed()` - Generate text embeddings

**Importance Scoring Rubric:**
```
10 (Critical)     → Identity facts, commitments, deadlines, safety
9  (Very Important) → Strong preferences, multi-step plans
8  (Important)    → Specific goals, detailed feedback
7  (Moderately)   → Distinct interests, medium-term tasks
5-6 (Somewhat)    → Useful details, mild preferences
3-4 (Low)         → Simple Q&A, generic chit-chat
1-2 (Minimal)     → Off-topic, ephemeral, redundant
```

**Example Flow:**
```
User says: "My name is Sarah and I prefer short movies"
         ↓
Importance evaluation: 0.85 (identity) + 0.60 (preference)
         ↓
Both pass threshold (> 0.55)
         ↓
Generate embeddings
         ↓
Store in database as 2 separate memories
```

---

### 2. **em-analytics** (Conversation Labeling Worker)

**File:** `server/app/modals/workers/label_conversations.py`

**Purpose:** Classify conversations by user engagement and emotional dependency risk.

**How it works:**
1. Fetches all conversations for a companion
2. Batches conversations (25 at a time)
3. Uses LLM to classify each conversation:
   - **Engagement:** `not_engaged` | `engaged` | `very_engaged`
   - **Dependency Risk:** `no_risk` | `some_risk`
4. Stores labels with confidence scores

**Implementation Status:** ✅ **FULLY IMPLEMENTED**
- Called from: `/api/analytics/companions/{id}/label-conversations` endpoint
- Triggered: Manually via API or scheduled jobs
- Used by: Analytics dashboard

**LLM Providers (fallback chain):**
1. OpenRouter (google/gemini-2.5-flash-lite) - **Primary**
2. OpenAI (gpt-4.1-nano) - **Fallback 1**
3. OpenAI (gpt-4.1-mini) - **Fallback 2**

**Output Example:**
```json
{
  "engagement_label": "very_engaged",
  "engagement_confidence": 0.85,
  "dependency_risk_label": "some_risk",
  "dependency_confidence": 0.72,
  "model": "google/gemini-2.5-flash-lite",
  "provider": "google"
}
```

**Use Cases:**
- Monitor user engagement trends
- Identify at-risk users showing emotional dependency
- Analytics for companion effectiveness
- Research on conversation patterns

---

### 3. **em-privacy** (PII Redaction Worker)

**File:** `server/app/modals/workers/redact_conversation.py`

**Purpose:** Detect and redact personally identifiable information (PII) in conversations.

**How it works:**
1. Fetches all messages in a conversation
2. For each message:
   - **Step 1:** LLM identifies PII terms (not indices)
   - **Step 2:** Deterministically locate spans using regex
   - **Step 3:** Apply regex fallback patterns
   - **Step 4:** Merge and deduplicate spans
3. Stores PII spans in `messages.pii_spans` column
4. Frontend can then display redacted view

**Implementation Status:** ✅ **FULLY IMPLEMENTED**
- Called from: `/api/analytics/conversations/{id}/privacy/redact` endpoint
- Triggered: Manually via privacy settings UI
- Storage: JSON array of `{label, start, end}` objects

**PII Types Detected:**
- `PERSON` - Names (first, last, nicknames)
- `EMAIL` - Email addresses
- `PHONE` - Phone numbers
- `ADDRESS` - Street/postal addresses
- `DOB` - Birthdays
- `SSN` - Social security numbers
- `CARD` - Credit card numbers
- `BANK` - Bank account numbers
- `GEO` - Precise geolocation
- `URL` - URLs identifying a person
- `HANDLE` - Usernames/social handles
- `GOV_ID` - Government IDs

**Detection Methods:**
1. **LLM-based** (Gemini Flash Lite / GPT-4.1)
2. **Regex patterns** (emails, phones, SSNs, cards)
3. **Heuristic patterns** ("my name is...", "dear...")

**Example:**
```
Input: "My name is John Smith and my email is john@example.com"
Output: [
  {label: "PERSON", start: 11, end: 21},  // "John Smith"
  {label: "EMAIL", start: 39, end: 56}    // "john@example.com"
]
```

---

### 4. **em-summary** (Conversation Summarization Worker)

**File:** `server/app/modals/workers/summarize_conversation.py`

**Purpose:** Generate concise summaries of conversations and store them as memories.

**How it works:**
1. Fetches entire conversation transcript
2. Linearizes messages (role: content format)
3. Uses LLM to generate bullet-point summary
4. Focuses on:
   - User identity/name
   - Stable preferences
   - Goals and plans
   - Decisions/actions taken
   - Deadlines/dates
   - Constraints
   - Unresolved questions
5. Generates embedding for summary
6. Stores as a special "summary" memory (importance: 0.7)

**Implementation Status:** ✅ **FULLY IMPLEMENTED**
- Called from: Background jobs after conversation ends
- Triggered: Can be manually invoked or scheduled
- LLM: gpt-4o-mini (configurable via `SUMMARY_MODEL`)

**Summary System Prompt:**
```
You are a helpful assistant that writes concise conversation summaries 
for an AI companion. Return bullet points capturing: user identity/name, 
stable preferences, goals and plans, decisions/actions taken, 
deadlines/dates, constraints, and unresolved questions. 
Focus on durable, memory-worthy facts. Keep to 8–15 bullets, each short.
```

**Example Output:**
```markdown
- User is Sarah, a software engineer
- Prefers movies under 90 minutes
- Dislikes movies that drag on after plot resolution
- Specifically requested drama films
- Doesn't enjoy comedy
- Was recommended "Requiem for a Dream"
```

**Benefits:**
- Captures conversation essence in compact form
- Searchable via vector similarity
- Improves long-term context retention
- Reduces token usage for future prompts

---

### 5. **em-db** (Database Gateway Service)

**File:** `server/app/modals/services/db_gateway.py`

**Purpose:** Centralized PostgreSQL connection pool for all Modal workers.

**Why it exists:**
- **Problem:** Each worker creating its own DB connection is slow and wasteful
- **Solution:** Shared connection pool that all workers can use
- **Benefits:** 
  - Faster job execution (reuses connections)
  - Lower DB load (connection pooling)
  - Consistent transaction handling

**Implementation Status:** ✅ **FULLY IMPLEMENTED**
- Used by: All 4 worker apps
- Scaling: 0-1 containers, 128 max concurrent requests
- Pool size: 16 connections per container

**Key Methods:**

#### Memory Operations
- `create_memories_batch(batch)` - Bulk insert memories
- `update_memories_batch(batch)` - Bulk update memories

#### Labeling Operations
- `start_labeling_job(job_id, companion_id, ...)` - Initialize job
- `get_contexts(conversation_ids)` - Fetch conversation messages
- `upsert_labels_batch(job_id, items)` - Store labels
- `mark_job_completed(job_id, processed, total, errors)` - Finish job

#### Privacy Operations
- `start_privacy_job(job_id, conversation_id)` - Initialize redaction
- `set_message_redactions_batch(job_id, items)` - Store PII spans
- `set_conversation_privacy_computed(conversation_id)` - Mark complete

#### Summary Operations
- `start_summary_job(job_id, conversation_id)` - Fetch conversation data
- `create_memories_batch(batch)` - Store summary as memory

**Configuration:**
```bash
MODAL_DB_APP=em-db
DBGW_MIN_CONTAINERS=0      # Scale to zero when idle
DBGW_MAX_CONTAINERS=1      # Max 1 container
DBGW_MAX_INPUTS=128        # 128 concurrent requests
DBGW_POOL_SIZE=16          # 16 DB connections per container
```

---

## 🔄 Data Flow Examples

### Memory Creation Flow (Voice Session)

```
1. User speaks: "My name is Ankit"
          ↓
2. OpenAI Realtime transcribes
          ↓
3. Backend stores message in DB
          ↓
4. Backend checks: memory_enabled = True
          ↓
5. Backend spawns Modal job:
   - App: em-memory
   - Function: ingest_memories
   - Payload: { content: "My name is Ankit", ... }
          ↓
6. Modal worker evaluates importance → 0.85
          ↓
7. Modal worker generates embedding
          ↓
8. Modal worker calls DbGateway.create_memories_batch()
          ↓
9. Memory stored in PostgreSQL
          ↓
10. Future conversations can retrieve this memory!
```

### Labeling Flow

```
1. User clicks "Label Conversations" button
          ↓
2. POST /api/analytics/companions/{id}/label-conversations
          ↓
3. Backend creates background_job row
          ↓
4. Backend spawns Modal job (em-analytics)
          ↓
5. Modal worker queries DbGateway for conversation IDs
          ↓
6. Modal worker processes in batches of 25:
   - Fetch messages via DbGateway
   - Call LLM for classification
   - Store labels via DbGateway
          ↓
7. Job status updates in background_jobs table
          ↓
8. Frontend polls for completion
```

---

## 🚀 Deployment & Management

### Deploy All Workers

```bash
cd /Users/mugdhagangal/emotion-machine/server
export PATH="$HOME/.local/bin:$PATH"

# Deploy all workers
uv run python app/scripts/modal_deploy.py
```

### Deploy Individual Workers

```bash
# Memory ingestion
uv run modal deploy app/modals/workers/memory_ingest.py

# Conversation labeling
uv run modal deploy app/modals/workers/label_conversations.py

# PII redaction
uv run modal deploy app/modals/workers/redact_conversation.py

# Conversation summarization
uv run modal deploy app/modals/workers/summarize_conversation.py

# Database gateway
uv run modal deploy app/modals/services/db_gateway.py
```

### View Running Apps

```bash
uv run modal app list
```

### View Logs

```bash
# Real-time logs for a specific app
uv run modal app logs em-memory

# Historical logs
uv run modal app logs em-memory --since 1h
```

### Monitor Job Status

```bash
# Check active containers
uv run modal container list

# Check function calls
uv run modal function list
```

---

## ⚙️ Configuration

### Environment Variables

**Backend Server** (`server/.env`):
```bash
# Modal Configuration
MODAL_DB_APP=em-db
MODAL_MEMORY_APP=em-memory
MODAL_SUMMARY_APP=em-summary
MODAL_PRIVACY_APP_NAME=em-privacy
MODAL_APP_NAME=em-analytics

# Database Gateway
DBGW_MIN_CONTAINERS=0
DBGW_MAX_CONTAINERS=1
DBGW_MAX_INPUTS=128
DBGW_POOL_SIZE=16

# Memory Service
MEMORY_EMBEDDING_MODEL=text-embedding-3-small
MEMORY_IMPORTANCE_MODEL=gpt-4o-mini
MEMORY_MIN_IMPORTANCE_WRITE=0.55

# Summary Service
SUMMARY_MODEL=gpt-4o-mini
```

**Modal Secrets** (stored in Modal.com):
```bash
# Create/update secrets
modal secret create em-service-secrets \
  DATABASE_DSN="postgresql://..." \
  OPENAI_API_KEY="sk-..." \
  OPENROUTER_API_KEY="sk-..." \
  MEMORY_EMBEDDING_MODEL="text-embedding-3-small" \
  MEMORY_IMPORTANCE_MODEL="gpt-4o-mini" \
  MEMORY_MIN_IMPORTANCE_WRITE="0.55"
```

---

## 📊 Usage & Implementation Status

| Worker | Fully Implemented? | Triggered By | Frequency |
|--------|-------------------|--------------|-----------|
| **Memory Ingestion** | ✅ Yes | Every message (if memory enabled) | High |
| **Conversation Labels** | ✅ Yes | Manual API call or scheduled | Low |
| **PII Redaction** | ✅ Yes | Manual privacy UI | On-demand |
| **Conversation Summary** | ✅ Yes | Background jobs (end of session) | Medium |
| **DB Gateway** | ✅ Yes | Used by all workers | High |

---

## 🐛 Recent Bug Fix

**Issue:** Memory ingestion was not working for voice sessions.

**Root Cause:** The code was checking the wrong location for `memory_enabled`:
```python
# ❌ WRONG (was looking in config JSON)
mem_enabled = comp_row.config.memory.enabled

# ✅ CORRECT (database column)
mem_enabled = comp_row.current_version.memory_enabled
```

**Fix Applied:** Updated `server/app/routers/sessions.py` line 990.

**Result:** Voice conversations now correctly create memories! 🎉

---

## 💡 Best Practices

1. **Cost Optimization**
   - Set `DBGW_MIN_CONTAINERS=0` to scale to zero when idle
   - Use importance threshold to filter low-value memories
   - Batch operations when possible

2. **Monitoring**
   - Check Modal logs regularly: `modal app logs em-memory`
   - Monitor database for memory growth
   - Watch for failed jobs in `background_jobs` table

3. **Development**
   - Test workers locally before deploying
   - Use Modal's dev environment for staging
   - Keep secrets in Modal, not in code

4. **Performance**
   - Increase `DBGW_MAX_INPUTS` for higher throughput
   - Adjust `MEMORY_MIN_IMPORTANCE_WRITE` to control memory volume
   - Use faster LLM models for cost/speed tradeoffs

---

## 🔗 Related Files

- **Workers:** `server/app/modals/workers/*.py`
- **Gateway:** `server/app/modals/services/db_gateway.py`
- **Dispatch:** `server/app/services/modal_gateway.py`
- **Memory Service:** `server/app/services/memory_service.py`
- **Deployment Script:** `server/app/scripts/modal_deploy.py`

---

## 📝 Summary

All **5 Modal workers are fully implemented and deployed**:
1. ✅ Memory ingestion (storing important messages with embeddings)
2. ✅ Conversation labeling (engagement & dependency risk classification)
3. ✅ PII redaction (privacy protection)
4. ✅ Conversation summarization (creating compact memory summaries)
5. ✅ Database gateway (centralized connection pool)

The system is production-ready and actively processing jobs! 🚀

