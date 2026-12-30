"""Location and integrity checks for the two official MiniLM assets."""

from hashlib import file_digest, sha1
from os import environ
from pathlib import Path

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_NAME = "model_quint8_avx2.onnx"
TOKENIZER_NAME = "tokenizer.json"
OFFICIAL_REPO = f"https://huggingface.co/{MODEL_ID}"
ASSETS = {
    MODEL_NAME: ("onnx", 23_046_789, "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    TOKENIZER_NAME: ("", 466_247, "cb202bfe2e3c98645018a6d12f182a434c9d3e02"),
}


def model_directory() -> Path:
    local_data = Path(environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    return local_data / "SmartFinanceAI" / "models" / "all-MiniLM-L6-v2" / REVISION


def asset_url(name: str) -> str:
    folder = ASSETS[name][0]
    path = f"{folder}/{name}" if folder else name
    return f"{OFFICIAL_REPO}/resolve/{REVISION}/{path}"


def verify_asset(path: Path, name: str) -> None:
    """Compare bytes with the model repository's LFS or Git metadata."""
    _, size, expected = ASSETS[name]
    if path.stat().st_size != size:
        raise ValueError(f"Unexpected size for {name}.")
    with path.open("rb") as source:
        if name == MODEL_NAME:
            actual = file_digest(source, "sha256").hexdigest()
        else:
            # Hugging Face publishes this tokenizer's ordinary Git blob ID.
            header = f"blob {size}\0".encode("ascii")
            digest = sha1(header, usedforsecurity=False)
            actual = file_digest(source, lambda: digest).hexdigest()
    if actual != expected:
        raise ValueError(f"Integrity check failed for {name}.")
