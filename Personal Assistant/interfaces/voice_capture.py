import os
import logging
import tempfile
import threading
import numpy as np
import sounddevice as sd
from pathlib import Path
from scipy.io.wavfile import write as wav_write

logger = logging.getLogger(__name__)

SAMPLE_RATE    = 16000   # Hz  — matches Vosk + Whisper expectation
WAIT_FOR_SPEECH= 5.0     # seconds to wait for user to START speaking
SILENCE_LIMIT  = 3.0     # seconds of silence to stop AFTER user has started speaking
SILENCE_THRESH = 0.05    # RMS amplitude below this = silence (raised from 0.01 to ignore background hum)
MAX_DURATION   = 30.0    # hard cap — stops after 30s even if talking


class VoiceCapture:
    """
    Records audio from the microphone after wake word detection.
    Stops automatically when the user goes silent.
    Transcribes using Whisper via W.AI API.
    """

    def __init__(self, on_transcript: callable, on_audio_level: callable = None):
        """
        Args:
            on_transcript:  Called with the transcribed text (str) when done.
            on_audio_level: Optional — called continuously with amplitude
                            float (0.0–1.0) to drive the sphere waveform.
        """
        self._on_transcript  = on_transcript
        self._on_audio_level = on_audio_level
        self._recording      = False
        self._lock           = threading.Lock()

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def start(self, initial_timeout: float = WAIT_FOR_SPEECH):
        """
        Begin recording in a background thread.
        Returns immediately — transcription callback fires when done.
        """
        with self._lock:
            if self._recording:
                logger.warning("Already recording — ignoring start()")
                return
            self._recording = True

        thread = threading.Thread(
            target=self._record_and_transcribe,
            args=(initial_timeout,),
            daemon=True,
            name="VoiceCaptureThread",
        )
        thread.start()

    def is_recording(self) -> bool:
        return self._recording

    # ------------------------------------------------------------------ #
    #  Recording loop                                                      #
    # ------------------------------------------------------------------ #

    def _record_and_transcribe(self, initial_timeout: float):
        logger.info("🔴 Recording started — speak now...")

        frames        = []
        silent_frames = 0
        total_frames  = 0

        # How many consecutive silent chunks = SILENCE_LIMIT seconds
        chunk_size         = 1024
        chunks_per_second  = SAMPLE_RATE / chunk_size
        
        max_initial_silent = int(initial_timeout * chunks_per_second)
        max_trailing_silent= int(SILENCE_LIMIT * chunks_per_second)
        max_total_chunks   = int(MAX_DURATION * chunks_per_second)

        has_spoken = False

        try:
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype=np.int16,
                blocksize=chunk_size,
            ) as stream:

                while self._recording:
                    chunk, _ = stream.read(chunk_size)
                    frames.append(chunk.copy())
                    total_frames += 1

                    # Calculate RMS amplitude for silence detection + UI
                    rms = self._rms(chunk)
                    if self._on_audio_level:
                        # Normalise to 0.0–1.0 for the sphere waveform
                        level = min(1.0, rms / 0.1)
                        self._on_audio_level(level)

                    # Silence detection
                    if rms < SILENCE_THRESH:
                        silent_frames += 1
                    else:
                        silent_frames = 0   # reset on any sound
                        has_spoken = True   # mark that speech has begun

                    # Stop conditions
                    current_limit = max_trailing_silent if has_spoken else max_initial_silent
                    
                    if silent_frames >= current_limit:
                        logger.info("🔇 Silence detected — stopping recording")
                        break
                    if total_frames >= max_total_chunks:
                        logger.info("⏱️ Max duration reached — stopping recording")
                        break

        except Exception as e:
            logger.error("Recording error: %s", e)
            with self._lock:
                self._recording = False
            return

        with self._lock:
            self._recording = False

        if not frames:
            logger.warning("No audio captured")
            return

        # Stitch frames together
        audio = np.concatenate(frames, axis=0)
        logger.info(
            "✅ Captured %.1f seconds of audio (%d samples)",
            len(audio) / SAMPLE_RATE,
            len(audio),
        )

        if not has_spoken:
            logger.info("🚫 Skipping transcription: No speech detected (pure silence).")
            self._on_transcript("")
            return

        # Transcribe
        transcript = self._transcribe(audio)
        if transcript:
            logger.info("📝 Transcript: %s", transcript)
        else:
            logger.warning("Empty transcript — nothing to process")
            
        # Always trigger callback so the UI knows recording stopped
        self._on_transcript(transcript)

    # ------------------------------------------------------------------ #
    #  Transcription                                                       #
    # ------------------------------------------------------------------ #

    def _transcribe(self, audio: np.ndarray) -> str:
        """Save to temp WAV file and send to Whisper via Groq."""
        api_key = os.environ.get("GROQ_API_KEY", "").strip()

        if not api_key:
            logger.error("GROQ_API_KEY not set in .env - Please add it!")
            return ""

        # Write audio to a temp WAV file
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_write(tmp.name, SAMPLE_RATE, audio)
            tmp_path = tmp.name

        try:
            from openai import OpenAI
            # Groq provides an OpenAI-compatible endpoint
            client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")

            with open(tmp_path, "rb") as f:
                result = client.audio.transcriptions.create(
                    model="whisper-large-v3",
                    file=f,
                    language="en",   # change if you speak another language
                )
            return result.text.strip()

        except Exception as e:
            logger.error("Whisper transcription failed: %s", e)
            return ""

        finally:
            Path(tmp_path).unlink(missing_ok=True)

    # ------------------------------------------------------------------ #
    #  Helper                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _rms(chunk: np.ndarray) -> float:
        """Root Mean Square amplitude — measures loudness."""
        samples = chunk.astype(np.float32) / 32768.0   # normalise int16 → float
        return float(np.sqrt(np.mean(samples ** 2)))