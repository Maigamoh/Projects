import asyncio
import logging
import os
import tempfile
from pathlib import Path
from telegram import Update, Message
from telegram.ext import (
    Application, # the main bot object
    CommandHandler, # Listen for /start or /help
    MessageHandler, # Listen for any message
    ContextTypes, # Type hint for the bot context
    filters,# help decide what kind of message to listen for
)
from telegram.constants import ChatAction

logger = logging.getLogger(__name__)

class TelegramBot:
    """
    Gideon's Telegram interface.
    Handles text, voice, images, and documents.
    Everything funnels into _process() — which we upgrade in Step 5.
    """

    def __init__(self, token: str, brain=None):
        self._token = token
        self._brain = brain
        self._app = Application.builder().token(token).build()
        # Load persisted chat_id from .env so push_to_user works without a prior message
        saved_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self._chat_id = int(saved_id) if saved_id else None
        self._loop = None      # Event loop, set when run() starts
        self._pending_analysis = None
        self._processed_updates = set() # Track update IDs to prevent duplicate processing
        self._register_handlers()

    def _persist_chat_id(self, chat_id: int):
        """Saves the chat_id to .env so it survives restarts."""
        if self._chat_id == chat_id:
            return  # Already saved, skip
        self._chat_id = chat_id
        env_path = ".env"
        try:
            lines = open(env_path).readlines()
            with open(env_path, "w") as f:
                for line in lines:
                    if line.startswith("TELEGRAM_CHAT_ID="):
                        f.write(f"TELEGRAM_CHAT_ID={chat_id}\n")
                    else:
                        f.write(line)
            os.environ["TELEGRAM_CHAT_ID"] = str(chat_id)
            logger.info(f"Saved TELEGRAM_CHAT_ID={chat_id} to .env")
        except Exception as e:
            logger.warning(f"Could not save TELEGRAM_CHAT_ID: {e}")

    def push_to_user(self, text: str):
        """
        Thread-safe push: sends `text` to the user's Telegram chat.
        Can be called from any thread (e.g. the voice/brain thread).
        """
        if not self._chat_id or not self._loop:
            logger.warning("push_to_user: no chat_id or loop yet — message dropped.")
            return
        async def _send():
            logger.info("📡 Pushing message to user via Telegram: %s...", text[:50])
            await self._app.bot.send_message(chat_id=self._chat_id, text=text)

        asyncio.run_coroutine_threadsafe(_send(), self._loop)

    # ------------------------------------------------------------------ #
    #  Handler registration                                                #
    # ------------------------------------------------------------------ #
    def _register_handlers(self):
        self._app.add_handler(CommandHandler("start", self._handle_start))
        self._app.add_handler(CommandHandler("help",  self._handle_help))
        self._app.add_handler(CommandHandler("clear", self._handle_clear))

        # Text
        self._app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_text)
        )
        # Voice & audio
        self._app.add_handler(MessageHandler(filters.VOICE,        self._handle_voice))
        self._app.add_handler(MessageHandler(filters.AUDIO,        self._handle_voice))
        self._app.add_handler(MessageHandler(filters.VIDEO_NOTE,   self._handle_voice))

        # Images (photos + image files)
        self._app.add_handler(MessageHandler(filters.PHOTO,        self._handle_image))
        self._app.add_handler(
            MessageHandler(
                filters.Document.IMAGE,
                self._handle_image,
            )
        )

        # Documents (PDF, DOCX, TXT, etc.)
        self._app.add_handler(
            MessageHandler(
                filters.Document.ALL & ~filters.Document.IMAGE,
                self._handle_document,
            )
        )


    #  Commands                                                            #

    async def _handle_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(
            "👋 Hello! I'm your personal AI assistant.\n\n"
            "You can talk to me by:\n"
            "• ✍️  Typing a message\n"
            "• 🎙️  Sending a voice note\n"
            "• 🖼️  Sending an image (I can read and analyse it)\n"
            "• 📎  Sending a document (PDF, Word, text files)\n\n"
            "I'm still being set up — more powers coming soon!\n"
            "Use /help to see all commands."
        )

    async def _handle_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(
            "🛠️ *Commands*\n\n"
            "/start — Welcome message\n"
            "/clear — Reset conversation history\n"
            "/help  — Show this message\n\n"
            "📨 *You can also send me:*\n"
            "• Text messages\n"
            "• Voice notes (I'll transcribe them)\n"
            "• Images (I'll analyse / read text in them)\n"
            "• Documents: PDF, Word, plain text",
            parse_mode="Markdown",
        )

    async def _handle_clear(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        # We'll hook this into conversation history in Step 2
        context.user_data.clear()
        await update.message.reply_text("🧹 Conversation cleared! Let's start fresh.")

    # ------------------------------------------------------------------ #
    #  Message handlers                                                    #
    # ------------------------------------------------------------------ #

    async def _handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        self._persist_chat_id(update.message.chat_id)
        text = update.message.text.strip()
        await self._process(update, context, text=text)

    async def _handle_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        self._chat_id = update.message.chat_id
        """Transcribe voice note / audio / video note, then process as text."""
        await update.message.reply_chat_action(ChatAction.TYPING)

        msg = update.message
        file_obj = msg.voice or msg.audio or msg.video_note
        if not file_obj:
            await msg.reply_text("⚠️ Could not read the audio file.")
            return

        # Download the audio to a temp file
        tg_file = await context.bot.get_file(file_obj.file_id)
        suffix = ".ogg" if msg.voice or msg.video_note else Path(file_obj.file_name or "audio.mp3").suffix
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            await tg_file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        transcript = await self._transcribe(tmp_path)
        Path(tmp_path).unlink(missing_ok=True)

        if not transcript:
            await msg.reply_text("⚠️ I couldn't transcribe the audio. Please try again.")
            return

        # Show the user what was transcribed
        await msg.reply_text(f"🎙️ _Transcribed:_ {transcript}", parse_mode="Markdown")
        await self._process(update, context, text=transcript)

    async def _handle_image(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Download image and pass it to the AI for analysis / OCR."""
        self._chat_id = update.message.chat_id
        await update.message.reply_chat_action(ChatAction.TYPING)

        msg = update.message
        caption = msg.caption or ""

        # Get the highest resolution photo
        if msg.photo:
            tg_file = await context.bot.get_file(msg.photo[-1].file_id)
            suffix = ".jpg"
        else:
            tg_file = await context.bot.get_file(msg.document.file_id)
            suffix = Path(msg.document.file_name or "image.jpg").suffix

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            await tg_file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        image_bytes = Path(tmp_path).read_bytes()
        Path(tmp_path).unlink(missing_ok=True)

        # Store image bytes as pending and let the brain analyse them as a prompt
        import base64
        img_b64 = base64.b64encode(image_bytes).decode()
        prompt = f"{caption or 'Please analyse this image.'} [IMAGE_DATA_B64:{suffix}:{len(img_b64)} chars — vision not yet available, treat as described by user]"

        await self._process(
            update, context,
            text=caption or "Please analyse this image and describe what you see.",
            image_bytes=image_bytes,
            image_suffix=suffix,
        )

    async def _handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Extract text from documents and pass to the AI."""
        self._chat_id = update.message.chat_id
        await update.message.reply_chat_action(ChatAction.TYPING)

        msg = update.message
        doc = msg.document
        caption = msg.caption or ""
        filename = doc.file_name or "file"
        suffix = Path(filename).suffix.lower()

        tg_file = await context.bot.get_file(doc.file_id)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            await tg_file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        extracted = self._extract_document_text(tmp_path, suffix)
        Path(tmp_path).unlink(missing_ok=True)

        if extracted is None:
            await msg.reply_text(
                f"⚠️ I can't read *{filename}* yet (unsupported format).\n"
                "Supported: .txt, .pdf, .docx, .md, .csv",
                parse_mode="Markdown",
            )
            return

        await msg.reply_text(
            f"📎 *{filename}* received ({len(extracted):,} chars extracted).",
            parse_mode="Markdown",
        )

        prompt = f"{caption}\n\n[Document: {filename}]\n{extracted}" if caption else \
                 f"[Document: {filename}]\n{extracted}"
        await self._process(update, context, text=prompt)

    # ------------------------------------------------------------------ #
    #  Core process method — will be replaced in Step 2 with AI call      #
    # ------------------------------------------------------------------ #

    async def _process(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        text: str = "",
        image_bytes: bytes | None = None,
        image_suffix: str = ".jpg",
    ):
        """
        Central method that receives all normalised input and passes it to GideonBrain.
        """
        msg = update.message
        self._chat_id = msg.chat_id

        # Prevent duplicate processing of the same update ID (Telegram retries)
        if update.update_id in self._processed_updates:
            logger.info("🚫 Skipping duplicate update ID: %s", update.update_id)
            return
        self._processed_updates.add(update.update_id)
        # Keep set size manageable
        if len(self._processed_updates) > 1000:
            self._processed_updates.clear()

        await msg.reply_chat_action(ChatAction.TYPING)

        if not self._brain:
            await msg.reply_text("⚠️ Gideon's brain is not connected yet.")
            return

        # Build full prompt — if image was sent, mention it in the text
        full_prompt = text
        if image_bytes:
            size_kb = len(image_bytes) // 1024
            full_prompt = (
                f"[The user sent an image ({size_kb} KB, {image_suffix}). "
                f"Vision analysis is not yet available — respond based on the caption/prompt below.]\n"
                f"User's caption/request: {text}"
            )

        # Run process_text in a background thread so we don't block the async loop
        reply_text = await asyncio.to_thread(self._brain.process_text, full_prompt)

        if reply_text:
            logger.info("📤 Sending direct reply via Telegram: %s...", reply_text[:50])
            await msg.reply_text(reply_text)
        else:
            await msg.reply_text("⚠️ Gideon didn't have anything to say.")


    # ------------------------------------------------------------------ #
    #  Transcription helper                                                #
    # ------------------------------------------------------------------ #

    async def _transcribe(self, audio_path: str) -> str:
        """
        Transcribe audio using Whisper via W.AI (OpenAI-compatible).
        Falls back gracefully if not yet configured.
        """
        api_key  = os.environ.get("WAI_API_KEY")
        base_url = os.environ.get("WAI_BASE_URL")

        if not api_key or not base_url:
            return ""  # Will work once .env is fully filled in Step 2

        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key, base_url=base_url)
            with open(audio_path, "rb") as f:
                result = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=f,
                )
            return result.text.strip()
        except Exception as e:
            logger.warning("Transcription failed: %s", e)
            return ""

    # ------------------------------------------------------------------ #
    #  Document text extraction                                           #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _extract_document_text(path: str, suffix: str) -> str | None:
        """Extract plain text from supported document formats."""
        try:
            if suffix in (".txt", ".md", ".csv", ".json"):
                return Path(path).read_text(errors="replace")

            elif suffix == ".pdf":
                try:
                    import pypdf
                    reader = pypdf.PdfReader(path)
                    return "\n".join(page.extract_text() or "" for page in reader.pages)
                except ImportError:
                    logger.warning("pypdf not installed. Run: pip install pypdf")
                    return None

            elif suffix == ".docx":
                try:
                    import docx
                    doc = docx.Document(path)
                    return "\n".join(p.text for p in doc.paragraphs)
                except ImportError:
                    logger.warning("python-docx not installed. Run: pip install python-docx")
                    return None

        except Exception as e:
            logger.error("Document extraction error: %s", e)
            return None

        return None  # Unsupported format

    # ------------------------------------------------------------------ #
    #  Run                                                                 #
    # ------------------------------------------------------------------ #

    def run(self):
        logger.info("Gideon is online via Telegram. Press Ctrl+C to stop.")
        # Capture the running event loop so push_to_user() can safely schedule
        # coroutines from background threads (e.g., the voice/brain thread).
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._app.run_polling(allowed_updates=Update.ALL_TYPES)