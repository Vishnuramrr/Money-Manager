"""Persistent local document storage backed by Chroma's embedded client."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock

from .embedding_assets import MODEL_ID, REVISION
from .embeddings import EmbeddingBusy, limit_embedding_threads

COLLECTION_NAME = "financial-knowledge"
STORE_PATH = Path(__file__).resolve().parents[1] / "data" / "chromadb"
CONTENT_HASH = "_sf_content_sha256"
INDEX_METADATA = {"embedding_model": MODEL_ID, "embedding_revision": REVISION}


class KnowledgeError(Exception):
    """A knowledge-index operation failed."""


class KnowledgeUnavailable(KnowledgeError):
    pass


class DocumentConflict(KnowledgeError):
    pass


class DocumentMissing(KnowledgeError):
    pass


def _metadata_for_read(metadata):
    return {key: value for key, value in (metadata or {}).items() if key != CONTENT_HASH}


class KnowledgeStore:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path
        self._collection = None
        self._initialization = Lock()
        self._writes = Lock()

    @contextmanager
    def pause_indexing(self):
        """Hold the document writer gate while Ollama is generating."""
        if not self._writes.acquire(blocking=False):
            raise EmbeddingBusy("Knowledge document indexing is in progress.")
        try:
            yield
        finally:
            self._writes.release()

    def _get_collection(self):
        with self._initialization:
            if self._collection is not None:
                return self._collection
            try:
                # Chroma also imports NumPy, including on an empty-collection read.
                limit_embedding_threads()
                from chromadb import PersistentClient
                from chromadb.config import Settings

                client = PersistentClient(path=str(self.path.resolve()), settings=Settings(
                    chroma_api_impl="chromadb.api.rust.RustBindingsAPI",
                    anonymized_telemetry=False,
                    chroma_otel_granularity="none",
                    allow_reset=False,
                ))
                collection = client.get_or_create_collection(
                    name=COLLECTION_NAME,
                    embedding_function=None,
                    configuration={"hnsw": {"space": "cosine", "num_threads": 2}},
                    metadata=INDEX_METADATA,
                )
                if (collection.metadata != INDEX_METADATA
                        or collection.configuration["hnsw"]["space"] != "cosine"
                        or collection.configuration.get("embedding_function") is not None):
                    raise ValueError("The collection is incompatible with the local MiniLM index.")
                self._collection = collection
            except Exception as error:
                raise KnowledgeUnavailable("The local knowledge index could not be opened.") from error
            return self._collection

    @contextmanager
    def _use(self):
        collection = self._get_collection()
        from chromadb.errors import ChromaError

        try:
            yield collection
        except (ChromaError, OSError) as error:
            raise KnowledgeUnavailable("The local knowledge index could not complete the request.") from error

    @staticmethod
    def _record(collection, document_id):
        row = collection.get(ids=[document_id], include=["documents", "metadatas"])
        if not row["ids"]:
            raise DocumentMissing("The document does not exist.")
        return row["documents"][0], row["metadatas"][0] or {}

    @staticmethod
    def _check_content(collection, digest, *, keep_id=None):
        matches = collection.get(where={CONTENT_HASH: digest}, include=[], limit=2)
        if any(document_id != keep_id for document_id in matches["ids"]):
            raise DocumentConflict("This content is already in the knowledge index.")

    def add(self, document_id, content, metadata, embed):
        with self._writes, self._use() as collection:
            if collection.get(ids=[document_id], include=[])["ids"]:
                raise DocumentConflict("This document ID is already in use.")
            digest = sha256(content.encode("utf-8")).hexdigest()
            self._check_content(collection, digest)
            vector = embed(content)
            collection.add(ids=[document_id], documents=[content], embeddings=[vector],
                           metadatas=[{**metadata, CONTENT_HASH: digest}])

    def get(self, document_id):
        with self._use() as collection:
            content, metadata = self._record(collection, document_id)
            return {"id": document_id, "content": content, "metadata": _metadata_for_read(metadata)}

    def update(self, document_id, content, metadata, embed):
        with self._writes, self._use() as collection:
            old_content, old_metadata = self._record(collection, document_id)
            digest = sha256(content.encode("utf-8")).hexdigest()
            self._check_content(collection, digest, keep_id=document_id)
            replaced = {**metadata, CONTENT_HASH: digest}
            # Chroma merges metadata updates and removes keys whose new value is None.
            patch = {key: None for key in old_metadata.keys() - replaced.keys()}
            patch.update(replaced)
            if content == old_content:
                collection.update(ids=[document_id], metadatas=[patch])
            else:
                vector = embed(content)
                collection.update(ids=[document_id], documents=[content], metadatas=[patch], embeddings=[vector])

    def delete(self, document_id):
        with self._writes, self._use() as collection:
            if not collection.get(ids=[document_id], include=[])["ids"]:
                raise DocumentMissing("The document does not exist.")
            collection.delete(ids=[document_id])

    def search(self, query, limit, embed):
        with self._use() as collection:
            count = collection.count()
            if count == 0:
                return []
            result = collection.query(
                query_embeddings=[embed(query)], n_results=min(count, limit),
                include=["documents", "metadatas", "distances"],
            )
            matches = []
            for document_id, content, metadata, distance in zip(
                result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0], strict=True,
            ):
                # Float rounding in the index can yield tiny values beyond the cosine range.
                distance = min(2.0, max(0.0, distance))
                matches.append({"id": document_id, "content": content, "metadata": _metadata_for_read(metadata),
                                "distance": distance, "similarity": 1.0 - distance})
            return matches


LOCAL_KNOWLEDGE = KnowledgeStore()
