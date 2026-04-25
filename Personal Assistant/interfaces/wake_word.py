import logging
import threading
import numpy as np
import sounddevice as sd
import json
from vosk import Model, KaldiRecognizer
from pathlib import Path

logger = logging.getLogger(__name__)

WAKE_WORDS = ("gideon", "hey gideon", "google", "hey google")


class WakeWordDetector:
    """
    Listens for "Hey Gideon" (or "Hey Google") using Vosk.
    """

    def __init__(self, on_detected: callable):
        self._on_detected = on_detected
        self._running = False
        self._thread = None

        model_path = "models/vosk-model-small-en-us-0.15"
        if not Path(model_path).exists():
            raise FileNotFoundError(
                f"Vosk model not found at '{model_path}'\n"
                "Download from: https://alphacephei.com/vosk/models\n"
                "Extract to: models/vosk-model-small-en-us-0.15"
            )

        self._model = Model(model_path)
        self._recognizer = KaldiRecognizer(self._model, 16000)

    def start(self):
        """Start listening in a background thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._listen_loop,
            daemon=True,
            name="WakeWordThread",
        )
        self._thread.start()
        logger.info("🎤 Wake word detector started — say 'Hey Gideon'!")

    def stop(self):
        """Stop listening."""
        self._running = False
        logger.info("Wake word detector stopped.")

    def _listen_loop(self):
        try:
            with sd.InputStream(
                samplerate=16000, channels=1, blocksize=4000, dtype=np.int16
            ) as stream:
                logger.info("Microphone open — listening for 'Hey Gideon'")

                while self._running:
                    try:
                        audio_data, _ = stream.read(4000)

                        if self._recognizer.AcceptWaveform(audio_data.tobytes()):
                            # Full utterance recognised
                            result = json.loads(self._recognizer.Result())
                            spoken = result.get("text", "").strip().lower()
                            if spoken:
                                logger.info("Heard: '%s'", spoken)
                                if any(w in spoken for w in WAKE_WORDS):
                                    logger.info("🎙️ Wake word detected!")
                                    self._on_detected()
                        else:
                            # Log partials at DEBUG level so you can see
                            # what Vosk is picking up in real time
                            partial = json.loads(self._recognizer.PartialResult())
                            p = partial.get("partial", "").strip()
                            if p:
                                logger.debug("Partial: '%s'", p)

                    except Exception as e:
                        if self._running:
                            logger.error("Audio processing error: %s", e)
                        break

        except Exception as e:
            logger.error("Microphone initialization error: %s", e)