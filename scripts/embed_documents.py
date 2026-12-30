"""Stream a local JSONL file through the same single-slot API used by FastAPI clients."""

from argparse import ArgumentParser
from json import JSONDecodeError, dumps, load, loads
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


def request_vector(port: int, text: str) -> dict:
    request = Request(
        f"http://127.0.0.1:{port}/api/embeddings",
        data=dumps({"text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    opener = build_opener(ProxyHandler({}))
    for attempt in range(6):
        try:
            with opener.open(request, timeout=30) as response:
                return load(response)
        except HTTPError as error:
            with error:
                status = error.code
            if status != 429 or attempt == 5:
                raise ValueError(f"Embedding API returned HTTP {status}.") from None
            sleep(1)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=Path, help="UTF-8 JSONL with an id and text on each line")
    parser.add_argument("--port", type=int, default=8000, help="Local FastAPI port")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    try:
        with args.documents.open(encoding="utf-8-sig") as source:
            for number, line in enumerate(source, 1):
                if not line.strip():
                    continue
                try:
                    document = loads(line)
                    if not isinstance(document, dict) or not isinstance(document.get("text"), str) or "id" not in document:
                        raise ValueError("Expected a JSON object with id and text.")
                    result = request_vector(args.port, document["text"])
                except (JSONDecodeError, ValueError, URLError, TimeoutError) as error:
                    raise SystemExit(f"Line {number}: {error}") from None
                print(dumps({"id": document["id"], **result}), flush=True)
    except OSError as error:
        raise SystemExit(f"Cannot read the document file: {error}") from None


if __name__ == "__main__":
    main()
