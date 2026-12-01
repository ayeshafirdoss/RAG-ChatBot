import os
import uuid
import logging
from collections import OrderedDict
from pathlib import Path
from typing import List, Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)


def is_bot_rag_enabled(
    voice_settings: Optional[dict] = None,
    models: Optional[dict] = None,
    rag_documents: Optional[list] = None,
) -> bool:
    """True only when this bot explicitly allows RAG retrieval.

    Priority:
      1) voice_settings/models flag: rag_enabled | enable_rag | ragEnabled | use_rag
      2) non-empty rag_documents list
    """
    for source in (voice_settings or {}, models or {}):
        for key in ("rag_enabled", "enable_rag", "ragEnabled", "use_rag"):
            if key in source and source[key] is not None:
                return _is_truthy(str(source[key]))
    docs = rag_documents or []
    if isinstance(docs, list) and any(str(d or "").strip() for d in docs):
        return True
    return False


def _is_truthy(value: str) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def convert_pdf_to_txt(pdf_path: Path) -> Path:
    """Extract PDF text → write sibling .txt → return that path.

    Module-level helper used by bot_service:
        from services.rag_service import convert_pdf_to_txt
    """
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError("pypdf is required: pip install pypdf") from e

    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    reader = PdfReader(str(pdf_path))
    parts: List[str] = []
    for page in reader.pages:
        t = page.extract_text() or ""
        if t.strip():
            parts.append(t.strip())
    text = "\n\n".join(parts).strip()
    if not text:
        raise ValueError(f"No extractable text in PDF: {pdf_path.name}")

    txt_path = pdf_path.with_suffix(".txt")
    txt_path.write_text(text, encoding="utf-8")
    logger.info(
        "RAG PDF→TXT %s → %s chars=%s",
        pdf_path.name,
        txt_path.name,
        len(text),
    )
    return txt_path


def _chunk_text(text: str, max_chars: int = 1200, overlap: int = 200) -> List[str]:
    if not text:
        return []
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: List[str] = []
    current: List[str] = []
    current_len = 0

    def flush():
        nonlocal current, current_len
        if not current:
            return
        chunk = " ".join(current).strip()
        if chunk:
            chunks.append(chunk)
        current = []
        current_len = 0

    for para in paragraphs:
        if len(para) > max_chars:
            flush()
            step = max_chars - overlap if max_chars > overlap else max_chars
            for i in range(0, len(para), step):
                piece = para[i : i + max_chars].strip()
                if piece:
                    chunks.append(piece)
            continue
        if current_len + len(para) + 1 > max_chars:
            flush()
            if chunks and overlap > 0:
                tail = chunks[-1][-overlap:]
                current = [tail, para]
                current_len = len(tail) + len(para)
            else:
                current = [para]
                current_len = len(para)
        else:
            current.append(para)
            current_len += len(para) + 1
    flush()
    return chunks


class RagService:
    def __init__(self) -> None:
        self.enabled = _is_truthy(os.getenv("RAG_ENABLED", "true"))
        self.collection = os.getenv("RAG_COLLECTION", "rag_chunks")
        self.embedding_model = os.getenv("RAG_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
        try:
            self.vector_size = int(os.getenv("RAG_EMBEDDING_DIM", "0") or "0")
        except ValueError:
            self.vector_size = 0
        self.max_context_chars = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "4000"))
        self.top_k = int(os.getenv("RAG_TOP_K", "4"))
        self.chunk_chars = int(os.getenv("RAG_CHUNK_CHARS", "1200"))
        self.chunk_overlap = int(os.getenv("RAG_CHUNK_OVERLAP", "200"))

        try:
            from utils.config import get_qdrant_url

            self.qdrant_url = os.getenv("QDRANT_URL") or get_qdrant_url() or "http://127.0.0.1:6333"
        except Exception:
            self.qdrant_url = os.getenv("QDRANT_URL", "http://127.0.0.1:6333")
        self.qdrant_api_key = os.getenv("QDRANT_API_KEY")
        self._embed_cache: OrderedDict[str, List[float]] = OrderedDict()
        self._embed_cache_limit = 256

        self._client: Optional[QdrantClient] = None
        self._embedder: Optional[SentenceTransformer] = None

        if not self.enabled:
            logger.info("RAG is disabled via RAG_ENABLED")
            return

        # 1) Load embedder FIRST so vector dimension is known (required by Qdrant)
        try:
            self._embedder = SentenceTransformer(self.embedding_model)
            if not self.vector_size:
                self.vector_size = int(self._embedder.get_sentence_embedding_dimension())
            logger.info(
                "RAG embedder ready model=%s dim=%s",
                self.embedding_model,
                self.vector_size,
            )
        except Exception as e:
            logger.error("Failed to initialize sentence-transformers model: %s", e)
            self.enabled = False
            return

        if self.vector_size <= 0:
            # last-resort default for all-MiniLM-L6-v2
            self.vector_size = 384
            logger.warning("RAG vector_size was 0; defaulting to %s", self.vector_size)

        # 2) Connect Qdrant and ensure collection with valid size
        try:
            self._client = QdrantClient(
                url=self.qdrant_url,
                api_key=self.qdrant_api_key,
                timeout=10,
            )
            self._ensure_collection()
        except Exception as e:
            logger.error("Failed to initialize Qdrant client: %s", e)
            self.enabled = False
            return

    def _ensure_collection(self) -> None:
        if not self._client:
            return
        if self.vector_size <= 0:
            raise ValueError(f"Cannot create Qdrant collection with vector_size={self.vector_size}")
        try:
            self._client.get_collection(self.collection)
        except Exception:
            self._client.create_collection(
                collection_name=self.collection,
                vectors_config=qmodels.VectorParams(
                    size=self.vector_size,
                    distance=qmodels.Distance.COSINE,
                ),
            )
            logger.info(
                "RAG created Qdrant collection=%s dim=%s",
                self.collection,
                self.vector_size,
            )

    def _embed(self, text: str) -> List[float]:
        cached = self._embed_cache.get(text)
        if cached:
            return cached
        if not self._embedder:
            return []
        vector = self._embedder.encode(text).tolist()
        self._embed_cache[text] = vector
        if len(self._embed_cache) > self._embed_cache_limit:
            self._embed_cache.popitem(last=False)
        return vector

    def index_file(self, bot_id: str, stored_name: str, original_name: str, path: Path) -> None:
        """Chunk + embed + upsert. Expects .txt / .md (PDF should be converted first)."""
        if not self.enabled or not self._client or not self._embedder:
            logger.warning(
                "RAG index skipped (service not ready) bot_id=%s file=%s enabled=%s",
                bot_id,
                stored_name,
                self.enabled,
            )
            return
        path = Path(path)
        if not path.exists():
            logger.warning("RAG indexing skipped (missing file): %s", path)
            return
        if path.suffix.lower() not in {".txt", ".md"}:
            logger.warning("RAG indexing skipped (unsupported file type): %s", path.name)
            return

        text = _read_text_file(path).strip()
        if not text:
            logger.warning("RAG indexing skipped (empty text): %s", path.name)
            return

        # Delete existing vectors for this bot+file first
        self.remove_document(bot_id, stored_name)
        chunks = _chunk_text(text, max_chars=self.chunk_chars, overlap=self.chunk_overlap)
        if not chunks:
            logger.warning("RAG indexing skipped (no chunks): %s", path.name)
            return

        points: List[qmodels.PointStruct] = []
        for idx, chunk in enumerate(chunks):
            vector = self._embed(chunk)
            if not vector:
                continue
            payload = {
                "bot_id": str(bot_id),
                "stored_name": stored_name,
                "original_name": original_name,
                "chunk_index": idx,
                "text": chunk,
            }
            points.append(
                qmodels.PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload)
            )

        if not points:
            logger.warning(
                "RAG indexing produced no vectors for bot_id=%s, file=%s",
                bot_id,
                stored_name,
            )
            return

        batch = 64
        for i in range(0, len(points), batch):
            self._client.upsert(
                collection_name=self.collection,
                points=points[i : i + batch],
            )
        logger.info(
            "RAG indexed %s chunks for bot_id=%s, file=%s",
            len(points),
            bot_id,
            stored_name,
        )

    def remove_document(self, bot_id: str, stored_name: str) -> None:
        if not self.enabled or not self._client:
            return
        if not stored_name:
            return
        flt = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="bot_id", match=qmodels.MatchValue(value=str(bot_id))
                ),
                qmodels.FieldCondition(
                    key="stored_name", match=qmodels.MatchValue(value=str(stored_name))
                ),
            ]
        )
        self._client.delete(
            collection_name=self.collection,
            points_selector=qmodels.FilterSelector(filter=flt),
        )

    def retrieve_context(self, bot_id: str, query: str) -> str:
        if not self.enabled or not self._client:
            return ""
        if not bot_id or not query:
            return ""
        vector = self._embed(query)
        if not vector:
            return ""

        score_threshold = float(os.getenv("RAG_SCORE_THRESHOLD", "0.30"))

        flt = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="bot_id", match=qmodels.MatchValue(value=str(bot_id))
                )
            ]
        )
        # qdrant-client v1.12+ removed Client.search(); use query_points (fallback: search).
        hits = self._query_points(
            vector=vector,
            limit=self.top_k,
            query_filter=flt,
            score_threshold=score_threshold,
        )

        chunks = []
        for hit in hits:
            score = getattr(hit, "score", None)
            if score is not None and score < score_threshold:
                continue
            payload = getattr(hit, "payload", None) or {}
            text = payload.get("text") or ""
            if text:
                chunks.append(text)

        if not chunks:
            return ""
        return "\n\n".join(chunks)[: self.max_context_chars]

    def _query_points(
        self,
        vector: List[float],
        limit: int,
        query_filter,
        score_threshold: float,
    ) -> list:
        """Vector search compatible with new and older qdrant-client APIs."""
        client = self._client
        if client is None:
            return []

        if hasattr(client, "query_points"):
            response = client.query_points(
                collection_name=self.collection,
                query=vector,
                limit=limit,
                with_payload=True,
                query_filter=query_filter,
                score_threshold=score_threshold,
            )
            # QueryResponse.points is a list of ScoredPoint
            return list(getattr(response, "points", None) or [])

        if hasattr(client, "search"):
            return list(
                client.search(
                    collection_name=self.collection,
                    query_vector=vector,
                    limit=limit,
                    with_payload=True,
                    query_filter=query_filter,
                    score_threshold=score_threshold,
                )
                or []
            )

        logger.error("QdrantClient has neither query_points nor search")
        return []


_RAG_SERVICE: Optional[RagService] = None


def get_rag_service() -> RagService:
    global _RAG_SERVICE
    if _RAG_SERVICE is None:
        _RAG_SERVICE = RagService()
    return _RAG_SERVICE
