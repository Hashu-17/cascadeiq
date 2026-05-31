"""Runbook retrieval: Ollama embeddings, with TF-IDF as a fallback when no embedding model is available."""
import logging
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

logger = logging.getLogger(__name__)
RUNBOOK_DIR = Path(__file__).with_name("runbooks")


def load_chunks() -> list[dict]:
    """One chunk per runbook section, prefixed with the runbook title so each chunk stands alone."""
    chunks = []
    for path in sorted(RUNBOOK_DIR.glob("*.md")):
        title, _, body = path.read_text().partition("\n")
        for section in body.split("\n## ")[1:]:
            heading, _, text = section.partition("\n")
            chunks.append({
                "runbook": path.stem,
                "section": heading.strip(),
                "text": f"{title.lstrip('# ').strip()} - {heading.strip()}\n{text.strip()}",
            })
    return chunks


class RunbookIndex:
    """embeddings: a LangChain Embeddings object (OllamaEmbeddings), or None for TF-IDF."""

    def __init__(self, embeddings=None):
        self.chunks = load_chunks()
        texts = [c["text"] for c in self.chunks]
        self.embeddings, self.vectors, self.mode = embeddings, None, "tfidf"
        if embeddings is not None:
            try:
                self.vectors = self._normalize(np.array(embeddings.embed_documents(texts)))
                self.mode = "embeddings"
            except Exception as exc:  # noqa: BLE001
                logger.warning("Embedding model unavailable (%s), using TF-IDF retrieval", exc)
        if self.vectors is None:
            self.tfidf = TfidfVectorizer(stop_words="english").fit(texts)
            self.tfidf_matrix = self.tfidf.transform(texts)

    @staticmethod
    def _normalize(m: np.ndarray) -> np.ndarray:
        return m / (np.linalg.norm(m, axis=-1, keepdims=True) + 1e-9)

    def search(self, query: str, k: int = 3) -> list[dict]:
        if self.mode == "embeddings":
            scores = self.vectors @ self._normalize(np.array(self.embeddings.embed_query(query)))
        else:
            scores = (self.tfidf_matrix @ self.tfidf.transform([query]).T).toarray().ravel()
        top = np.argsort(scores)[::-1][:k]
        return [{**self.chunks[i], "score": round(float(scores[i]), 3)} for i in top]
