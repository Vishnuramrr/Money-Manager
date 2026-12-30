"""Download just the pinned MiniLM ONNX graph and tokenizer to local app data."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from core.embedding_assets import ASSETS, asset_url, model_directory, verify_asset


def download() -> None:
    directory = model_directory()
    directory.mkdir(parents=True, exist_ok=True)
    for name, (_, expected_size, _) in ASSETS.items():
        destination = directory / name
        if destination.exists():
            verify_asset(destination, name)
            print(f"Already verified: {name}")
            continue
        temporary = None
        try:
            with urlopen(asset_url(name), timeout=45) as response, NamedTemporaryFile(
                dir=directory, suffix=".part", delete=False,
            ) as output:
                temporary = Path(output.name)
                remaining = expected_size
                while block := response.read(min(remaining + 1, 1024 * 1024)):
                    remaining -= len(block)
                    if remaining < 0:
                        raise ValueError(f"Download exceeded the published size for {name}.")
                    output.write(block)
            verify_asset(temporary, name)
            temporary.replace(destination)
            print(f"Downloaded and verified: {name}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(directory)


if __name__ == "__main__":
    download()
