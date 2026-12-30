"""Run local speech engines using in-memory pipes."""

from io import BytesIO
import os
from pathlib import Path
import subprocess
from threading import Lock
import wave

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WHISPER_DIRECTORY = PROJECT_ROOT / "runtime" / "whisper"
SAPI_SCRIPT = PROJECT_ROOT / "scripts" / "sapi-speak.ps1"
MIC_RATE = 16_000
SAPI_RATE = 22_050
SAMPLE_BYTES = 2
MAX_SECONDS = 30
MAX_AUDIO_BYTES = MIC_RATE * SAMPLE_BYTES * MAX_SECONDS + 4_096
MAX_SPEECH_CHARS = 2_000
TRANSCRIPTION_TIMEOUT = 60
SPEECH_TIMEOUT = 20


class VoiceError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def _pcm_wav(pcm, rate):
    output = BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, SAMPLE_BYTES, rate, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    return output.getvalue()


def _microphone_wav(audio):
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError(413, "voice_audio_too_large", "The recording exceeds the upload size limit.")
    try:
        if len(audio) < 12 or int.from_bytes(audio[4:8], "little") + 8 != len(audio):
            raise ValueError
        with wave.open(BytesIO(audio), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, SAMPLE_BYTES, MIC_RATE):
                raise ValueError
            frames = wav.getnframes()
            if frames > MIC_RATE * MAX_SECONDS:
                raise VoiceError(422, "voice_audio_too_long", "Record no more than 30 seconds at a time.")
            pcm = wav.readframes(frames + 1)
            if len(pcm) != frames * SAMPLE_BYTES:
                raise ValueError
    except (wave.Error, EOFError, ValueError):
        raise VoiceError(422, "voice_invalid_audio", "Send a complete 16 kHz mono 16-bit PCM WAV recording.") from None
    if not any(pcm):
        raise VoiceError(422, "voice_no_speech", "No speech was detected in the recording.")
    # Pass only validated PCM to Whisper, without any optional chunks from the request.
    return _pcm_wav(pcm, MIC_RATE)


def _run_engine(command, payload, timeout, operation, unavailable, *, unavailable_exit=None):
    try:
        return subprocess.run(
            command, input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except subprocess.TimeoutExpired:
        raise VoiceError(504, "voice_timeout", f"Local {operation} timed out. Try again.") from None
    except OSError:
        raise unavailable from None
    except subprocess.CalledProcessError as error:
        if error.returncode == unavailable_exit:
            raise unavailable from None
        raise VoiceError(502, "voice_engine_failed", f"Local {operation} failed. Check the voice setup and try again.") from None


class VoiceService:
    def __init__(self):
        self._transcribing = Lock()

    def transcribe(self, audio: bytes) -> str:
        wav = _microphone_wav(audio)
        if not self._transcribing.acquire(blocking=False):
            raise VoiceError(429, "voice_busy", "Local Whisper is already transcribing a recording.")
        try:
            executable = Path(os.environ.get("SMART_FINANCE_WHISPER_EXE") or WHISPER_DIRECTORY / "whisper-cli.exe")
            model = Path(os.environ.get("SMART_FINANCE_WHISPER_MODEL") or WHISPER_DIRECTORY / "ggml-base.en-q5_1.bin")
            setup = VoiceError(
                503, "whisper_unavailable",
                "Set up local Whisper first. Place whisper-cli.exe and ggml-base.en-q5_1.bin in runtime/whisper "
                "or set SMART_FINANCE_WHISPER_EXE and SMART_FINANCE_WHISPER_MODEL.",
            )
            if not executable.is_file() or not model.is_file():
                raise setup
            output = _run_engine(
                [str(executable.resolve()), "-m", str(model.resolve()), "-f", "-", "-l", "en",
                 "--no-gpu", "--threads", "4", "--no-prints", "--no-timestamps",
                 "--output-txt", "--output-file", "-"],
                wav, TRANSCRIPTION_TIMEOUT, "transcription", setup,
            )
            try:
                text = output.decode("utf-8").strip()
            except UnicodeDecodeError:
                raise VoiceError(502, "voice_engine_failed", "Local Whisper returned unreadable text.") from None
            if not text:
                raise VoiceError(422, "voice_no_speech", "No speech was detected in the recording.")
            return text
        finally:
            self._transcribing.release()

    def speak(self, text: str, *, voice: str | None = None) -> bytes:
        voice_description = f"a {voice}" if voice else "an"
        setup = VoiceError(
            503, "sapi_unavailable",
            f"Windows SAPI requires Windows PowerShell and {voice_description} U.S. English desktop voice.",
        )
        powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        if os.name != "nt" or not powershell.is_file() or not SAPI_SCRIPT.is_file():
            raise setup
        command = [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(SAPI_SCRIPT)]
        if voice:
            command.extend(["-VoiceGender", voice])
        pcm = _run_engine(
            command, text.encode("utf-8"), SPEECH_TIMEOUT, "speech synthesis", setup, unavailable_exit=2,
        )
        if not pcm or len(pcm) % SAMPLE_BYTES:
            raise VoiceError(502, "voice_engine_failed", "Windows SAPI returned invalid audio.")
        return _pcm_wav(pcm, SAPI_RATE)
