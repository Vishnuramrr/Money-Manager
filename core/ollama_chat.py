"""Bounded, loopback-only access to the installed Ollama model."""

import ctypes as c
from ctypes import wintypes as w
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MODEL = "llama3.2:3b-instruct-q4_K_M"
CONTEXT_TOKENS = 2048
COLD_MEMORY_MIB = 2560
WARM_MEMORY_MIB = 512
URL = "http://127.0.0.1:11434"
RESPONSE_LIMIT = 64 * 1024

EXCERPT_FORMAT = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"evidence_ids": {"type": "array", "maxItems": 3, "items": {"type": "string"}}},
    "required": ["evidence_ids"],
}


class ChatError(Exception):
    pass


class ChatBusy(ChatError):
    pass


class OllamaUnavailable(ChatError):
    pass


class GenerationTimeout(ChatError):
    pass


class GenerationFailed(ChatError):
    pass


class InsufficientMemory(ChatError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def available_memory_mib():
    if os.name == "nt":
        class Memory(c.Structure):
            _fields_ = [("length", w.DWORD), ("load", w.DWORD)] + [
                (name, c.c_uint64) for name in ("total", "available", "total_page", "available_page",
                                               "total_virtual", "available_virtual", "extended_virtual")
            ]

        status = Memory()
        status.length = c.sizeof(status)
        if not c.windll.kernel32.GlobalMemoryStatusEx(c.byref(status)):
            raise InsufficientMemory("Available system memory could not be checked.")
        return status.available // 2**20
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20
    except (ValueError, OSError):
        raise InsufficientMemory("Available system memory could not be checked.") from None


class OllamaChat:
    def __init__(self, memory_probe=available_memory_mib):
        self._opener = build_opener(ProxyHandler({}), NoRedirect())
        self._memory = memory_probe

    def _request(self, path, *, payload=None, timeout=4):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(URL + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read(RESPONSE_LIMIT + 1)
        except HTTPError as error:
            with error:
                message = error.read(4096).decode("utf-8", "replace").casefold()
            if any(term in message for term in ("more system memory", "out of memory", "failed to allocate", "paging file")):
                raise InsufficientMemory("Ollama could not allocate enough memory for the model.") from None
            if error.code in (404, 503):
                raise OllamaUnavailable("The local Ollama service or the installed model is unavailable.") from None
            if error.code in (408, 504):
                raise GenerationTimeout("The local model request timed out.") from None
            raise GenerationFailed("Ollama could not complete the model request.") from None
        except TimeoutError:
            raise GenerationTimeout("The local model request timed out.") from None
        except URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise GenerationTimeout("The local model request timed out.") from None
            raise OllamaUnavailable("Could not connect to Ollama on 127.0.0.1:11434.") from None
        except OSError:
            raise OllamaUnavailable("Could not complete the local Ollama connection.") from None

        if len(raw) > RESPONSE_LIMIT:
            raise GenerationFailed("Ollama returned an unexpectedly large response.")
        try:
            result = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            raise GenerationFailed("Ollama returned an invalid response.") from None
        if not isinstance(result, dict) or "error" in result:
            raise GenerationFailed("Ollama returned an invalid response.")
        return result

    def generate(self, messages):
        running = self._request("/api/ps").get("models")
        if not isinstance(running, list) or any(not isinstance(model, dict) for model in running):
            raise GenerationFailed("Ollama returned invalid model residency information.")
        if any(model.get("name") != MODEL for model in running):
            raise InsufficientMemory("Unload the other Ollama model before starting local chat.")
        warm = any(model.get("name") == MODEL and model.get("context_length") == CONTEXT_TOKENS for model in running)
        before = self._memory()
        floor = WARM_MEMORY_MIB if warm else COLD_MEMORY_MIB
        if before < floor:
            raise InsufficientMemory(f"Local chat needs at least {floor} MiB of available RAM for this request.")
        result = self._request("/api/chat", timeout=35, payload={
            "model": MODEL, "messages": messages, "stream": False, "format": EXCERPT_FORMAT,
            "keep_alive": "90s", "options": {"num_ctx": CONTEXT_TOKENS, "num_predict": 180, "temperature": 0},
        })
        after = self._memory()
        if after < WARM_MEMORY_MIB:
            try:
                self._request("/api/generate", payload={"model": MODEL, "keep_alive": 0})
            except ChatError:
                pass  # The configured keep-alive still bounds model residency.
        message = result.get("message")
        if (result.get("done") is not True or result.get("done_reason") == "length"
                or not isinstance(message, dict) or not isinstance(message.get("content"), str)):
            raise GenerationFailed("Ollama did not return a complete answer.")
        try:
            excerpts = json.loads(message["content"])
        except (ValueError, TypeError):
            raise GenerationFailed("Ollama returned an invalid answer format.") from None
        if not isinstance(excerpts, dict) or not isinstance(excerpts.get("evidence_ids"), list):
            raise GenerationFailed("Ollama returned an invalid answer format.")

        timings = {"model": MODEL, "context_tokens": CONTEXT_TOKENS, "model_warm": warm,
                   "available_memory_before_mib": before, "available_memory_after_mib": after}
        for key in ("total_duration", "load_duration", "eval_duration"):
            value = result.get(key)
            if type(value) is int and value >= 0:
                timings[f"{key}_ms"] = round(value / 1e6, 1)
        count, duration = result.get("eval_count"), result.get("eval_duration")
        if type(count) is int and count >= 0:
            timings["generated_tokens"] = count
            if type(duration) is int and duration > 0:
                timings["tokens_per_second"] = round(count * 1e9 / duration, 2)
        return excerpts["evidence_ids"], timings
