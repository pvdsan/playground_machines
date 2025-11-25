import os
import json
from typing import Any, Dict, List, Optional
import asyncpg
import modal

# Modal image and app (Prodigy-style)
image = modal.Image.debian_slim().pip_install("asyncpg")
app = modal.App("em-db")

@app.cls(
    image=image,
    timeout=60 * 60,
    scaledown_window=60 * 10,
    secrets=[modal.Secret.from_name("em-service-secrets")],
    min_containers=int(os.environ.get("DBGW_MIN_CONTAINERS", "0")), # DBGW_MIN_CONTAINERS=1
    max_containers=int(os.environ.get("DBGW_MAX_CONTAINERS", "1")),
)
@modal.concurrent(max_inputs=int(os.environ.get("DBGW_MAX_INPUTS", "128")))
class DbGateway:
    @modal.enter()
    async def _setup(self):
        self._pool: Optional[asyncpg.Pool] = None

    async def _ensure_pool(self):
        if self._pool is None:
            dsn = os.getenv("DATABASE_DSN")
            assert dsn, "DATABASE_DSN missing"
            self._pool = await asyncpg.create_pool(
                dsn,
                min_size=1,
                max_size=int(os.environ.get("DBGW_POOL_SIZE", "16")),
                statement_cache_size=0,
            )

    @modal.method()
    async def start_labeling_job(self, job_id: str, companion_id: str, skip_existing: bool = True, since: Optional[str] = None) -> List[str]:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            await conn.execute("UPDATE background_jobs SET status='RUNNING', started_at=NOW() WHERE id=$1", job_id)
            params: List[Any] = [companion_id]
            idx = 2
            since_clause = ""
            if since:
                since_clause = f"AND COALESCE(MAX(m.created_at), c.started_at) >= ${idx}"
                params.append(since)
                idx += 1
            if skip_existing:
                q = f"""
                SELECT c.id
                FROM conversations c
                LEFT JOIN (
                  SELECT conversation_id, analyzed_at FROM conversation_labels
                ) cl ON cl.conversation_id = c.id
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.companion_id = $1
                GROUP BY c.id, cl.analyzed_at, c.started_at
                HAVING COALESCE(MAX(m.created_at), c.started_at) > COALESCE(cl.analyzed_at, to_timestamp(0))
                {since_clause}
                ORDER BY COALESCE(MAX(m.created_at), c.started_at) DESC
                """
            else:
                q = f"""
                SELECT c.id
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.companion_id = $1
                GROUP BY c.id, c.started_at
                {since_clause}
                ORDER BY COALESCE(MAX(m.created_at), c.started_at) DESC
                """
            rows = await conn.fetch(q, *params)
            targets = [str(row["id"]) for row in rows]
            await conn.execute("UPDATE background_jobs SET total_items=$2 WHERE id=$1", job_id, len(targets))
            await conn.execute("SELECT pg_notify('job_updates', $1)", json.dumps({"id": job_id, "status": "RUNNING", "total_conversations": len(targets)}))
            return targets

    @modal.method()
    async def get_contexts(self, conversation_ids: List[str], max_chars: int = 20000, max_messages: int = 300) -> List[Dict[str, Any]]:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            rows = await conn.fetch(
                """
                SELECT conversation_id::text AS conversation_id, role, content, created_at
                FROM messages 
                WHERE conversation_id = ANY($1::uuid[])
                ORDER BY conversation_id, created_at
                """,
                conversation_ids,
            )
            grouped: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                cid = r["conversation_id"]
                grouped.setdefault(cid, []).append({"role": r["role"], "content": r["content"], "created_at": r["created_at"]})
            out: List[Dict[str, Any]] = []
            for cid, msgs in grouped.items():
                parts: List[str] = []
                for m in msgs[-max_messages:]:
                    role = m.get("role", "")
                    content = (m.get("content") or "").replace("\n\n", "\n").strip()
                    parts.append(f"{role}: {content}")
                text = "\n".join(parts)
                if len(text) > max_chars:
                    text = text[-max_chars:]
                out.append({"conversation_id": cid, "text": text})
            return out

    @modal.method()
    async def upsert_labels_batch(self, job_id: str, items: List[Dict[str, Any]]) -> None:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            async with conn.transaction():
                processed = len(items)
                errors = sum(1 for it in items if it.get("status") == "FAILED")
                for it in items:
                    await conn.execute(
                        """
                        INSERT INTO conversation_labels (
                          conversation_id, engagement_label, dependency_risk_label,
                          engagement_confidence, dependency_confidence, model, provider,
                          labels_version, job_id, status, error
                        ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                        ON CONFLICT (conversation_id) DO UPDATE SET
                          engagement_label = EXCLUDED.engagement_label,
                          dependency_risk_label = EXCLUDED.dependency_risk_label,
                          engagement_confidence = EXCLUDED.engagement_confidence,
                          dependency_confidence = EXCLUDED.dependency_confidence,
                          model = EXCLUDED.model,
                          provider = EXCLUDED.provider,
                          labels_version = EXCLUDED.labels_version,
                          job_id = EXCLUDED.job_id,
                          status = EXCLUDED.status,
                          error = EXCLUDED.error,
                          analyzed_at = now()
                        """,
                        it["conversation_id"],
                        it["engagement_label"],
                        it["dependency_risk_label"],
                        it.get("engagement_confidence"),
                        it.get("dependency_confidence"),
                        it.get("model"),
                        it.get("provider"),
                        it.get("labels_version", 1),
                        job_id,
                        it.get("status", "COMPLETED"),
                        it.get("error"),
                    )
    
    # ── Conversation summarization support ───────────────────────────────────
    @modal.method()
    async def start_summary_job(self, job_id: str, conversation_id: str) -> Dict[str, Any]:
        """Return messages + conversation meta and set total_items for the job."""
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            row = await conn.fetchrow(
                """
                SELECT c.external_user_id, c.companion_id
                FROM conversations c
                WHERE c.id = $1
                """,
                conversation_id,
            )
            if not row:
                raise RuntimeError("Conversation not found")
            msgs = await conn.fetch(
                """
                SELECT role, content, created_at
                FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at
                """,
                conversation_id,
            )
            await conn.execute(
                "UPDATE background_jobs SET total_items=$2 WHERE id=$1",
                job_id,
                len(msgs),
            )
            return {
                "companion_id": str(row["companion_id"]),
                "external_user_id": row["external_user_id"],
                "messages": [{
                    "role": r["role"],
                    "content": r["content"],
                    "created_at": str(r["created_at"]),
                } for r in msgs],
            }

    @modal.method()
    async def mark_job_completed(self, job_id: str, processed: int, total: int, errors: int) -> None:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            await conn.execute("UPDATE background_jobs SET status='COMPLETED', completed_at=NOW(), total_items=$2, processed_count=$3, error_count=$4 WHERE id=$1", job_id, total, processed, errors)
            await conn.execute("SELECT pg_notify('job_updates', $1)", json.dumps({"id": job_id, "status": "COMPLETED", "processed_count": processed, "total_conversations": total, "error_count": errors}))

    @modal.method()
    async def mark_job_failed(self, job_id: str, error: str) -> None:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            await conn.execute("UPDATE background_jobs SET status='FAILED', completed_at=NOW(), error=$2 WHERE id=$1", job_id, error)
            await conn.execute("SELECT pg_notify('job_updates', $1)", json.dumps({"id": job_id, "status": "FAILED", "error": error}))

    # ── Privacy redaction support ───────────────────────────────────────────

    @modal.method()
    async def start_privacy_job(self, job_id: str, conversation_id: str) -> List[Dict[str, Any]]:
        """Mark job RUNNING and return messages for the conversation (id, role, content). Also snapshot last_message_at."""
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            row = await conn.fetchrow(
                "SELECT MAX(created_at) AS last_message_at FROM messages WHERE conversation_id = $1",
                conversation_id,
            )
            await conn.execute(
                "UPDATE background_jobs SET status='RUNNING', started_at=NOW(), source_last_message_at=$2 WHERE id=$1",
                job_id,
                row["last_message_at"],
            )
            rows = await conn.fetch(
                """
                SELECT id::text AS message_id, role, content, created_at
                FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at
                """,
                conversation_id,
            )
            await conn.execute(
                "UPDATE background_jobs SET total_items=$2 WHERE id=$1",
                job_id,
                len(rows),
            )
            # notify RUNNING
            await conn.execute("SELECT pg_notify('job_updates', $1)", json.dumps({"id": job_id, "status": "RUNNING"}))
            return [dict(r) for r in rows]

    @modal.method()
    async def set_message_redactions_batch(self, job_id: str, items: List[Dict[str, Any]]) -> None:
        """Batch update messages with pii_spans and set redacted_at."""
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            async with conn.transaction():
                processed = 0
                errors = 0
                for it in items:
                    try:
                        await conn.execute(
                            "UPDATE messages SET pii_spans=$2::jsonb, redacted_at=NOW() WHERE id=$1",
                            it["message_id"],
                            json.dumps(it.get("pii_spans") or []),
                        )
                        processed += 1
                    except Exception:
                        errors += 1
                await conn.execute(
                    "UPDATE background_jobs SET processed_count = COALESCE(processed_count,0) + $2, error_count = COALESCE(error_count,0) + $3 WHERE id=$1",
                    job_id, processed, errors,
                )
            await conn.execute("SELECT pg_notify('job_updates', $1)", json.dumps({"id": job_id, "status": "RUNNING", "processed_count": processed, "error_count": errors}))

    @modal.method()
    async def set_conversation_privacy_computed(self, conversation_id: str) -> None:
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            await conn.execute(
                "UPDATE conversations SET privacy_last_computed_at = NOW() WHERE id = $1",
                conversation_id,
            )

    # ── Memory ingest support ─────────────────────────────────────────────

    @modal.method()
    async def create_memories_batch(self, items: List[Dict[str, Any]]) -> None:
        """Insert a batch of memories.

        Each item must include: companion_id, embedding (List[float]), importance, weight_user,
        modality, sender_type, is_core; and one of {content | message_id}.
        Optional: conversation_id, external_user_id, commentary.
        """
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            async with conn.transaction():
                for it in items:
                    vec_text = "[" + ",".join(f"{float(v):.8f}" for v in it["embedding"]) + "]"
                    await conn.execute(
                        """
                        INSERT INTO memories (
                            companion_id, content, embedding, importance, weight_user, modality,
                            commentary, conversation_id, sender_type, external_user_id, message_id, is_core
                        ) VALUES (
                            $1, $2, $3::vector, $4, $5, $6, $7, $8, $9, $10, $11, $12
                        )
                        """,
                        it.get("companion_id"),
                        it.get("content"),
                        vec_text,
                        float(it.get("importance", 0.5)),
                        float(it.get("weight_user", 1.0)),
                        it.get("modality", "text"),
                        it.get("commentary"),
                        it.get("conversation_id"),
                        it.get("sender_type", "user"),
                        it.get("external_user_id"),
                        it.get("message_id"),
                        bool(it.get("is_core", False)),
                    )

    @modal.method()
    async def update_memories_batch(self, items: List[Dict[str, Any]]) -> None:
        """Batch update memories. Each item must include memory_id and may
        include any of: content, embedding (List[float]), importance,
        commentary. If embedding is provided it is expected to match content.
        """
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            async with conn.transaction():
                for it in items:
                    mem_id = it.get("memory_id")
                    if not mem_id:
                        continue
                    fields: List[str] = []
                    args: List[Any] = []
                    if it.get("importance") is not None:
                        fields.append(f"importance = ${len(args)+1}")
                        args.append(float(it["importance"]))
                    if it.get("commentary") is not None:
                        fields.append(f"commentary = ${len(args)+1}")
                        args.append(it.get("commentary"))
                    if it.get("content") is not None:
                        fields.append(f"content = ${len(args)+1}")
                        args.append(it.get("content"))
                    if it.get("embedding") is not None:
                        vec_text = "[" + ",".join(f"{float(v):.8f}" for v in it["embedding"]) + "]"
                        fields.append(f"embedding = (${len(args)+1})::vector")
                        args.append(vec_text)
                    if not fields:
                        continue
                    args.append(mem_id)
                    sql = f"UPDATE memories SET {', '.join(fields)} WHERE id = ${len(args)}"
                    await conn.execute(sql, *args)
