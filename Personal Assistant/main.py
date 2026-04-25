import logging
import os
import sys
from dotenv import load_dotenv

load_dotenv()

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QObject, pyqtSignal, QTimer

from interfaces.telegram_bot import TelegramBot
from interfaces.sphere_ui    import SphereWidget, GideonState
from interfaces.wake_word    import WakeWordDetector
from interfaces.voice_capture import VoiceCapture
from interfaces.brain        import GideonBrain
from interfaces.tools        import set_telegram_callback

import threading

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN missing from .env")

    # ── Qt application (owns the sphere UI) ───────────────────────────
    qt_app = QApplication(sys.argv)
    sphere = SphereWidget()

    # ── Thread-safe bridge: background thread → Qt main thread ───────
    class _Bridge(QObject):
        wake_detected = pyqtSignal()
        transcript_received = pyqtSignal(str)
        audio_level_changed = pyqtSignal(float)
        bot_speaking_started = pyqtSignal()
        bot_speaking_ended = pyqtSignal()

    bridge = _Bridge()
    bridge.wake_detected.connect(lambda: sphere.set_state(GideonState.LISTENING))
    bridge.audio_level_changed.connect(sphere.set_audio_level)
    bridge.bot_speaking_started.connect(lambda: sphere.set_state(GideonState.SPEAKING))

    def on_bot_speaking_ended():
        """Auto-follow-up: after speaking, wait 10s for the user to reply naturally."""
        sphere.set_state(GideonState.LISTENING)
        voice_capture.start(initial_timeout=5.0)

    bridge.bot_speaking_ended.connect(on_bot_speaking_ended)

    # ── Create Telegram bot instance upfront (so we can pass push_to_user to brain) ──
    telegram_bot = TelegramBot(token=token)

    # Register the Telegram push callback so Gideon's tools can send messages
    set_telegram_callback(telegram_bot.push_to_user)

    # Initialize the LLM AI Brain
    # on_reply mirrors every voice response back to the user's Telegram chat
    brain = GideonBrain(
        on_speaking_started=lambda: bridge.bot_speaking_started.emit(),
        on_speaking_ended=lambda: bridge.bot_speaking_ended.emit(),
        on_reply=telegram_bot.push_to_user,
    )
    telegram_bot._brain = brain   # connect brain to bot after both are created
    
    def handle_transcript_main_thread(text: str):
        """Safely called on the main Qt thread."""
        if not text:
            # Transcription failed or was empty, go back to sleep
            sphere.set_state(GideonState.SLEEPING)
            return

        logger.info("Got transcript: %s", text)

        # Switch sphere to THINKING while AI processes
        sphere.set_state(GideonState.THINKING)

        # ── Send transcript to W.AI in a background thread ──
        # We start a new thread so we don't freeze the Qt UI animation while waiting for API responses
        threading.Thread(
            target=brain.process_and_speak,
            args=(text,),
            daemon=True,
            name="BrainThread",
        ).start()

    bridge.transcript_received.connect(handle_transcript_main_thread)

    # ── Voice capture ─────────────────────────────────────────────────
    def on_transcript(text: str):
        """Called when Whisper finishes transcribing (background thread)."""
        bridge.transcript_received.emit(text)

    def on_audio_level(level: float):
        """Feed mic amplitude to sphere waveform (background thread)."""
        bridge.audio_level_changed.emit(level)

    voice_capture = VoiceCapture(
        on_transcript=on_transcript,
        on_audio_level=on_audio_level,
    )

    # ── Wake word callback (called from background thread) ────────────
    def on_wake_word():
        import pygame
        # BARGE-IN: If Gideon is talking, shut him up immediately!
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            logger.info("🛑 Barge-in detected! Interrupting Gideon...")
            brain.stop()
            # Stopping him triggers `bot_speaking_ended`, which automatically 
            # cascades into starting `voice_capture` for the conversation.
            return

        if voice_capture.is_recording():
            return  # already listening — ignore double trigger

        logger.info("Wake word fired — emitting signal to Qt thread")
        bridge.wake_detected.emit()   # queued across threads automatically
        
        # Start recording immediately after wake word!
        voice_capture.start(initial_timeout=5.0)

    # ── Start wake word detector ───────────────────────────────────────
    detector = WakeWordDetector(on_detected=on_wake_word)
    detector.start()

    # ── Run Telegram bot in its own thread ────────────────────────────
    def run_telegram():
        telegram_bot.run()

    telegram_thread = threading.Thread(
        target=run_telegram,
        daemon=True,
        name="TelegramThread",
    )
    telegram_thread.start()

    logger.info("Gideon is ready. Say 'Hey Google' to wake me up!")

    # ── Start Qt event loop (blocks until app closes) ─────────────────
    exit_code = qt_app.exec()

    # ── Cleanup ───────────────────────────────────────────────────────
    detector.stop()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()