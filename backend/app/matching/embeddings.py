"""Text embeddings (384-d, cosine). Computed only in the worker: the API reads stored vectors.

Jobs are embedded from their title and the start of the description; profile facts from
their text. Vectors are L2-normalized, so cosine similarity is a dot product.
"""

import asyncio
import math
import uuid
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.jobs import Job
from app.db.models.profile import EMBEDDING_DIM, ProfileFact

log = get_logger(__name__)

JOB_TEXT_CHARS = 2000


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def normalize(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [float(x) / norm for x in vec]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two normalized vectors."""
    return float(sum(x * y for x, y in zip(a, b, strict=True)))


def mean_vector(vectors: Sequence[Sequence[float]]) -> list[float] | None:
    if not vectors:
        return None
    dim = len(vectors[0])
    return normalize([sum(v[i] for v in vectors) / len(vectors) for i in range(dim)])


class FastEmbedder:
    """BAAI/bge-small-en-v1.5 via fastembed (ONNX on CPU). Downloaded once to the cache dir."""

    def __init__(self, model_name: str, cache_dir: str) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name, cache_dir=cache_dir)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = [normalize(v.tolist()) for v in self._model.embed(list(texts), batch_size=32)]
        if out and len(out[0]) != EMBEDDING_DIM:
            raise ValueError(f"embedding model returned {len(out[0])} dimensions")
        return out


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    return FastEmbedder(s.embedding_model, s.embedding_cache_dir)


# bge v1.5 makes the query instruction optional; on our job data it ranked slightly worse
# with it, so the query is embedded as plain text.
QUERY_CHARS = 1500


async def embed_query(embedder: Embedder, text: str) -> list[float]:
    return (await _embed(embedder, [text[:QUERY_CHARS]]))[0]


def job_text(title: str, description: str) -> str:
    return f"{title}\n\n{description[:JOB_TEXT_CHARS]}"


async def _embed(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    # CPU-bound: keep the event loop free.
    return await asyncio.to_thread(embedder.embed, texts)


async def embed_missing_jobs(
    db: AsyncSession, embedder: Embedder, *, limit: int = 500, batch: int = 64
) -> int:
    """Embed open jobs that have no embedding yet (new, or whose text changed)."""
    done = 0
    while done < limit:
        rows = (
            await db.execute(
                select(Job.id, Job.title, Job.description_text)
                .where(Job.embedding.is_(None), Job.status == "open")
                .limit(min(batch, limit - done))
            )
        ).all()
        if not rows:
            break
        vectors = await _embed(embedder, [job_text(t, d) for _, t, d in rows])
        for (job_id, _, _), vec in zip(rows, vectors, strict=True):
            await db.execute(update(Job).where(Job.id == job_id).values(embedding=vec))
        await db.commit()
        done += len(rows)
    return done


async def embed_user_facts(db: AsyncSession, user_id: uuid.UUID, embedder: Embedder) -> int:
    rows = (
        await db.execute(
            select(ProfileFact.id, ProfileFact.text).where(
                ProfileFact.user_id == user_id, ProfileFact.embedding.is_(None)
            )
        )
    ).all()
    if not rows:
        return 0
    vectors = await _embed(embedder, [t for _, t in rows])
    for (fact_id, _), vec in zip(rows, vectors, strict=True):
        await db.execute(update(ProfileFact).where(ProfileFact.id == fact_id).values(embedding=vec))
    await db.commit()
    return len(rows)


def as_list(value: Any) -> list[float] | None:
    """pgvector returns numpy arrays; normalize to plain lists."""
    if value is None:
        return None
    return [float(x) for x in value]
