"""Lazy, single-request MiniLM embeddings with a CPU-only ONNX session."""

from contextlib import contextmanager
from os import environ
from pathlib import Path
from threading import Lock

from .embedding_assets import MODEL_NAME, TOKENIZER_NAME, model_directory, verify_asset

DIMENSIONS = 384
MAX_TOKENS = 256
MAX_TEXT_LENGTH = 4096
CPU_PROVIDER = "CPUExecutionProvider"


class EmbeddingBusy(Exception):
    """The single embedding slot is occupied."""


class EmbeddingUnavailable(Exception):
    """The local model could not be activated."""


def limit_embedding_threads():
    """Avoid NumPy's large default thread pool in this CPU-only service."""
    environ.setdefault("OPENBLAS_NUM_THREADS", "1")


class _MiniLM:
    def __init__(self, directory: Path):
        for name in (MODEL_NAME, TOKENIZER_NAME):
            verify_asset(directory / name, name)

        limit_embedding_threads()
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(directory / TOKENIZER_NAME))
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)

        options = ort.SessionOptions()
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(
            str(directory / MODEL_NAME), sess_options=options, providers=[CPU_PROVIDER],
        )
        if self.session.get_providers() != [CPU_PROVIDER]:
            raise EmbeddingUnavailable("The embedding session requires the CPU provider.")

    def encode(self, text: str) -> list[float]:
        tokens = self.tokenizer.encode(text)
        np = self.np
        feeds = {
            "input_ids": np.array([tokens.ids], dtype=np.int64),
            "attention_mask": np.array([tokens.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([tokens.type_ids], dtype=np.int64),
        }
        hidden, = self.session.run(["last_hidden_state"], feeds)
        mask = feeds["attention_mask"][..., None].astype(hidden.dtype)
        pooled = (hidden * mask).sum(axis=1)[0] / mask.sum(axis=1)[0]
        norm = np.linalg.norm(pooled)
        if pooled.shape != (DIMENSIONS,) or not np.isfinite(norm) or norm <= 0:
            raise EmbeddingUnavailable("MiniLM did not return a valid embedding.")
        return (pooled / norm).tolist()


class EmbeddingRuntime:
    """Share one lazy session and reject overlapping work before loading or encoding."""

    def __init__(self, directory: Path | None = None):
        self._directory = directory if directory is not None else model_directory()
        self._gate = Lock()
        self._model = None

    @contextmanager
    def reserve_slot(self):
        """Prevent overlapping inference and bulk embeddings during chat generation."""
        if not self._gate.acquire(blocking=False):
            raise EmbeddingBusy("The local embedding slot is busy.")
        try:
            yield
        finally:
            self._gate.release()

    def embed(self, text: str) -> list[float]:
        with self.reserve_slot():
            if self._model is None:
                try:
                    self._model = _MiniLM(self._directory)
                except Exception as error:
                    raise EmbeddingUnavailable(
                        "The local embedding model is unavailable. Check the verified model files and runtime.",
                    ) from error
            return self._model.encode(text)


LOCAL_EMBEDDINGS = EmbeddingRuntime()
