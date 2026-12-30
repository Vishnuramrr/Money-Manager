"""Exercise local voice endpoints without an installed Whisper binary."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless
from unittest.mock import Mock, patch
import wave

from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.voice import MAX_AUDIO_BYTES, MIC_RATE, SAPI_RATE, VoiceError, VoiceService


def recording(frames=160, *, rate=MIC_RATE, channels=1, sample=b"\x01\x00"):
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(sample * frames * channels)
    return output.getvalue()


class VoiceEngineTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.whisper = directory / "whisper-cli.exe"
        self.model = directory / "ggml-base.en-q5_1.bin"
        self.enterContext(patch.dict(os.environ, {
            "SMART_FINANCE_WHISPER_EXE": str(self.whisper),
            "SMART_FINANCE_WHISPER_MODEL": str(self.model),
        }))
        self.service = VoiceService()

    def install_fixtures(self):
        self.whisper.touch()
        self.model.touch()

    def test_missing_executable_or_model_reports_setup(self):
        with patch("core.voice.subprocess.run") as engine:
            for executable_present in (False, True):
                with self.subTest(executable_present=executable_present):
                    if executable_present:
                        self.whisper.touch()
                    with self.assertRaises(VoiceError) as outcome:
                        self.service.transcribe(recording())
                    self.assertEqual((outcome.exception.status, outcome.exception.code), (503, "whisper_unavailable"))
                    self.assertIn("ggml-base.en-q5_1.bin", str(outcome.exception))
            engine.assert_not_called()

    def test_whisper_receives_wav_on_stdin_and_returns_english_text(self):
        self.install_fixtures()
        wav = recording()
        with patch("core.voice.subprocess.run", return_value=Mock(stdout=b"  Monthly groceries. \r\n")) as engine:
            self.assertEqual(self.service.transcribe(wav), "Monthly groceries.")
        arguments, = engine.call_args.args
        self.assertEqual(arguments[:7], [str(self.whisper.resolve()), "-m", str(self.model.resolve()),
                                         "-f", "-", "-l", "en"])
        self.assertEqual(arguments[-3:], ["--output-txt", "--output-file", "-"])
        self.assertEqual(engine.call_args.kwargs["input"], wav)
        self.assertEqual(engine.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(engine.call_args.kwargs["timeout"], 60)

    def test_whisper_timeout_releases_transcription_slot(self):
        self.install_fixtures()
        with patch("core.voice.subprocess.run", side_effect=[
            subprocess.TimeoutExpired("private executable detail", 60),
            Mock(stdout=b"Next request."),
        ]):
            with self.assertRaises(VoiceError) as outcome:
                self.service.transcribe(recording())
            self.assertEqual((outcome.exception.status, outcome.exception.code), (504, "voice_timeout"))
            self.assertNotIn("private", str(outcome.exception))
            self.assertEqual(self.service.transcribe(recording()), "Next request.")

    def test_whisper_engine_failure_and_unreadable_text_do_not_leak_details(self):
        self.install_fixtures()
        attempts = (
            (subprocess.CalledProcessError(1, "private path", stderr=b"private transcript"), 502, "voice_engine_failed"),
            (PermissionError("private path"), 503, "whisper_unavailable"),
            (Mock(stdout=b"\xff"), 502, "voice_engine_failed"),
            (Mock(stdout=b"\r\n "), 422, "voice_no_speech"),
        )
        for result, status, code in attempts:
            with self.subTest(code=code), patch("core.voice.subprocess.run", side_effect=[result]):
                with self.assertRaises(VoiceError) as outcome:
                    self.service.transcribe(recording())
                self.assertEqual((outcome.exception.status, outcome.exception.code), (status, code))
                self.assertNotIn("private", str(outcome.exception))

    def test_whisper_rejects_a_second_transcription_while_one_is_running(self):
        self.install_fixtures()
        started, release = Event(), Event()

        def blocked_engine(*args, **kwargs):
            started.set()
            if not release.wait(5):
                raise AssertionError("Test did not release Whisper.")
            return Mock(stdout=b"First answer.")

        with patch("core.voice.subprocess.run", side_effect=blocked_engine) as engine, ThreadPoolExecutor() as pool:
            first = pool.submit(self.service.transcribe, recording())
            try:
                self.assertTrue(started.wait(3))
                with self.assertRaises(VoiceError) as outcome:
                    self.service.transcribe(recording())
                self.assertEqual((outcome.exception.status, outcome.exception.code), (429, "voice_busy"))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5), "First answer.")
            engine.assert_called_once()

    @skipUnless(os.name == "nt", "SAPI adapter is Windows-only.")
    def test_sapi_receives_plain_text_on_stdin_and_returns_a_wav(self):
        text = 'The total is ₹5,000. <break time="1s"/>'
        pcm = b"\x01\x00" * 160
        with patch("core.voice.subprocess.run", return_value=Mock(stdout=pcm)) as engine:
            audio = self.service.speak(text)
        self.assertEqual(engine.call_args.kwargs["input"], text.encode("utf-8"))
        self.assertNotIn(text, engine.call_args.args[0])
        with wave.open(BytesIO(audio), "rb") as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (SAPI_RATE, 1, 2))
            self.assertEqual(wav.readframes(160), pcm)

    @skipUnless(os.name == "nt", "SAPI adapter is Windows-only.")
    def test_sapi_rejects_invalid_output_and_reports_timeout(self):
        for failure, status in ((Mock(stdout=b"\x01"), 502), (subprocess.TimeoutExpired("SAPI", 20), 504)):
            with self.subTest(status=status), patch("core.voice.subprocess.run", side_effect=[failure]):
                with self.assertRaises(VoiceError) as outcome:
                    self.service.speak("Ready.")
                self.assertEqual(outcome.exception.status, status)


class VoiceAPITests(IsolatedAsyncioTestCase):
    def client(self, voice=None):
        app = create_app(voice_service=VoiceService() if voice is None else voice)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1")

    async def test_voice_routes_return_text_and_uncached_wave_audio(self):
        engine = Mock()
        engine.transcribe.return_value = "How much did I spend?"
        engine.speak.return_value = recording(rate=SAPI_RATE)
        async with self.client(engine) as client:
            result = await client.post("/api/voice/transcribe", content=recording(), headers={"Content-Type": "audio/wav"})
            self.assertEqual(result.json(), {"text": "How much did I spend?"})
            self.assertEqual(result.headers["Cache-Control"], "no-store")
            result = await client.post("/api/voice/speak", json={"text": "A local answer."})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["Content-Type"], "audio/wav")
            self.assertEqual(result.headers["Cache-Control"], "no-store")
            self.assertEqual(result.content, engine.speak.return_value)
            routes = (await client.get("/openapi.json")).json()["paths"]
        self.assertEqual([key for key in routes if key.startswith("/api/ai/")], ["/api/ai/chat"])
        engine.transcribe.assert_called_once_with(recording())
        engine.speak.assert_called_once_with("A local answer.")

    async def test_speech_passes_selected_voice_and_rejects_unknown_voice(self):
        engine = Mock()
        engine.speak.return_value = recording(rate=SAPI_RATE)
        async with self.client(engine) as client:
            for choice in ("male", "female"):
                response = await client.post("/api/voice/speak", json={"text": "Ready.", "voice": choice})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Content-Type"], "audio/wav")
                engine.speak.assert_called_with("Ready.", voice=choice)
            response = await client.post("/api/voice/speak", json={"text": "Ready.", "voice": "other"})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(engine.speak.call_count, 2)

    async def test_invalid_audio_is_rejected_before_launching_whisper(self):
        wav = recording()
        cases = (
            (b"private input", 422, "voice_invalid_audio"),
            (wav[:-2], 422, "voice_invalid_audio"),
            (recording(rate=8_000), 422, "voice_invalid_audio"),
            (recording(channels=2), 422, "voice_invalid_audio"),
            (recording(frames=MIC_RATE * 30 + 1), 422, "voice_audio_too_long"),
            (recording(sample=b"\x00\x00"), 422, "voice_no_speech"),
        )
        with patch("core.voice.subprocess.run") as engine:
            async with self.client() as client:
                for audio, status, code in cases:
                    with self.subTest(code=code):
                        result = await client.post("/api/voice/transcribe", content=audio, headers={"Content-Type": "audio/wav"})
                        self.assertEqual(result.status_code, status)
                        self.assertEqual(result.json()["error"]["code"], code)
                        self.assertNotIn("private", result.text)
            engine.assert_not_called()

    async def test_streamed_upload_is_capped_without_content_length(self):
        async def oversized():
            yield b"x" * MAX_AUDIO_BYTES
            yield b"x"

        engine = Mock()
        async with self.client(engine) as client:
            result = await client.post("/api/voice/transcribe", content=oversized(), headers={"Content-Type": "audio/wav"})
        self.assertEqual(result.status_code, 413)
        engine.transcribe.assert_not_called()

    async def test_stalled_upload_times_out_before_launching_an_engine(self):
        async def slow():
            await asyncio.sleep(.25)
            yield recording()

        engine = Mock()
        with patch("api.routes.voice.BODY_TIMEOUT", .02):
            async with self.client(engine) as client:
                result = await client.post("/api/voice/transcribe", content=slow(), headers={"Content-Type": "audio/wav"})
        self.assertEqual(result.status_code, 408)
        self.assertEqual(result.json()["error"]["code"], "voice_upload_timeout")
        engine.transcribe.assert_not_called()

    async def test_wrong_mime_and_invalid_speech_text_are_rejected(self):
        engine = Mock()
        async with self.client(engine) as client:
            result = await client.post("/api/voice/transcribe", content=recording(), headers={"Content-Type": "audio/webm"})
            self.assertEqual(result.status_code, 415)
            for body in ({"text": " "}, {"text": 123}, {"text": "x" * 2001}, {"text": "a", "voice": "other"}):
                with self.subTest(body_type=type(body.get("text")).__name__):
                    result = await client.post("/api/voice/speak", json=body)
                    self.assertEqual(result.status_code, 422)
                    self.assertEqual(result.json()["error"]["code"], "voice_invalid_text")
            malformed = await client.post("/api/voice/speak", content=b'{"text":"private',
                                          headers={"Content-Type": "application/json"})
            self.assertEqual(malformed.status_code, 422)
            self.assertNotIn("private", malformed.text)
        self.assertFalse(engine.mock_calls)

    async def test_local_errors_keep_the_standard_contract(self):
        engine = Mock()
        cases = ((503, "whisper_unavailable"), (504, "voice_timeout"), (429, "voice_busy"), (502, "voice_engine_failed"))
        async with self.client(engine) as client:
            for status, code in cases:
                with self.subTest(code=code):
                    engine.transcribe.side_effect = VoiceError(status, code, "Safe message.")
                    result = await client.post("/api/voice/transcribe", content=recording(), headers={"Content-Type": "audio/wav"})
                    self.assertEqual(result.status_code, status)
                    self.assertEqual(result.json(), {"error": {"code": code, "message": "Safe message."}})
                    self.assertEqual(result.headers["Cache-Control"], "no-store")
                    if status == 429:
                        self.assertEqual(result.headers["Retry-After"], "1")

    async def test_voice_endpoints_keep_existing_origin_protection(self):
        engine = Mock()
        async with self.client(engine) as client:
            result = await client.post("/api/voice/speak", json={"text": "Test."},
                                       headers={"Origin": "https://example.com"})
        self.assertEqual(result.status_code, 403)
        engine.speak.assert_not_called()
