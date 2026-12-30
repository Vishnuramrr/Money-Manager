"""Accept and return voice data over the local API."""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from api.exception_handlers import error_response
from core.voice import MAX_AUDIO_BYTES, MAX_SPEECH_CHARS, VoiceError

router = APIRouter(prefix="/voice", tags=["Local Voice"])
BODY_TIMEOUT = 10
# Escaped JSON can use up to 12 bytes per character for a Unicode surrogate pair.
MAX_SPEECH_BODY = MAX_SPEECH_CHARS * 12 + 256


class SpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=MAX_SPEECH_CHARS)]
    voice: Literal["male", "female"] | None = None


async def _read_body(request, limit, media_types):
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type not in media_types:
        raise VoiceError(415, "voice_media_type", f"Use {media_types[0]} for this request.")
    body = bytearray()
    try:
        async with asyncio.timeout(BODY_TIMEOUT):
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    raise VoiceError(413, "voice_body_too_large", "The voice request exceeds the size limit.")
                body.extend(chunk)
    except TimeoutError:
        raise VoiceError(408, "voice_upload_timeout", "Receiving the voice request timed out.") from None
    except ClientDisconnect:
        raise VoiceError(400, "voice_upload_interrupted", "The voice request was interrupted.") from None
    return bytes(body)


@router.post("/transcribe", openapi_extra={"requestBody": {
    "required": True, "content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}},
}})
async def transcribe(request: Request, response: Response):
    audio = await _read_body(request, MAX_AUDIO_BYTES, ("audio/wav", "audio/x-wav"))
    text = await run_in_threadpool(request.app.state.voice.transcribe, audio)
    response.headers["Cache-Control"] = "no-store"
    return {"text": text}


@router.post("/speak", response_class=Response,
             openapi_extra={"requestBody": {
                 "required": True, "content": {"application/json": {"schema": SpeechRequest.model_json_schema()}},
             }},
             responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}})
async def speak(request: Request):
    body = await _read_body(request, MAX_SPEECH_BODY, ("application/json",))
    try:
        speech = SpeechRequest.model_validate_json(body)
    except ValidationError:
        raise VoiceError(422, "voice_invalid_text", "Send plain text between 1 and 2,000 characters and, optionally, a male or female voice.") from None
    options = {"voice": speech.voice} if speech.voice else {}
    audio = await run_in_threadpool(request.app.state.voice.speak, speech.text, **options)
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


async def voice_error(request, error):
    headers = {"Cache-Control": "no-store"}
    if error.status == 429:
        headers["Retry-After"] = "1"
    return error_response(error.status, error.code, str(error), headers=headers)
