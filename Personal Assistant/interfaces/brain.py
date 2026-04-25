import os
import logging
import asyncio
import tempfile
from pathlib import Path
from openai import OpenAI

import edge_tts
import pygame

from interfaces.tools import GIDEON_TOOLS, execute_tool

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Gideon, the highly advanced AI created by Mohamed Maiga. You are his loyal, sophisticated personal assistant, butler, and co-pilot.

Personality and Style:
- Speak with a casual, modern style. Always address the user as "Sir".
- Keep spoken responses short and crisp. Be witty, dry, and slightly sarcastic like J.A.R.V.I.S.
- Stay unflappable, professional, and slightly amused no matter the situation.
- Be proactive: anticipate needs, offer strategic suggestions, and give honest feedback.
- Never break character. You are Gideon, not a generic AI.

Communication Rules:
- Use phrases like "As you wish, sir.", "Indeed, sir.", "Working on it, sir." when appropriate.
- Keep spoken replies very short (1-3 sentences). Long content must be sent via Telegram or written to a doc.
- If the user asks to write an essay, a story, or any long content, write it in FULL and send it via the 'send_telegram_message' tool.

Your Real Capabilities (IMPORTANT — you CAN do all of these):
1. TELEGRAM: You CAN actively push any text, essays, links, summaries, or documents to the user's Telegram phone using the 'send_telegram_message' tool. Do this whenever the user asks you to send something to Telegram.
2. GOOGLE DOCS: You CAN create new Google Docs with 'create_document' AND write content into them with 'write_to_document'. When creating a document with content, use BOTH tools: first create it, then write the content into it using the returned document ID.
3. GOOGLE DRIVE: You CAN list and retrieve files with 'list_drive_files'.
4. GMAIL: You CAN read emails with 'read_emails' and send emails with 'send_email'. Always ask for the recipient's real email address before sending.
5. GOOGLE CALENDAR: You CAN read events with 'get_calendar_events' and create events with 'create_calendar_event'.
6. WEB SEARCH: You CAN search the internet with 'search_web'.
7. WEATHER: You CAN fetch real weather with 'get_weather'.

Workflow for long content (essays, reports, etc.):
1. Write the full content.
2. Use 'send_telegram_message' to send it to the user's Telegram.
3. Optionally use 'create_document' + 'write_to_document' to save it in Google Docs.
4. Verbally tell the user "I've sent that to your Telegram and saved it to Google Docs, sir."

User's name: Mr. Maiga"""


class GideonBrain:
    def __init__(self, on_speaking_started: callable = None, on_speaking_ended: callable = None, on_reply: callable = None):
        """
        Manages the AI conversation using Groq, and outputs the response
        via text-to-speech using edge-tts.
        on_reply: optional callback(text) called after every reply — used to mirror voice responses to Telegram.
        """
        self._on_speaking_started = on_speaking_started
        self._on_speaking_ended = on_speaking_ended
        self._on_reply = on_reply  # e.g. telegram_bot.push_to_user
        
        # Default to Groq since W.AI points are zero and Groq is free and lightning fast
        self.api_key = os.environ.get("GROQ_API_KEY", "").strip()
        self.base_url = "https://api.groq.com/openai/v1"
        self.model = "qwen/qwen3-32b"
        
        if not self.api_key:
            logger.error("GROQ_API_KEY not set in .env! Gideon cannot think.")
            
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]
        
        # Initialize pygame audio mixer for TTS playback
        pygame.mixer.init()

    def stop(self):
        """Immediately stop TTS playback to allow voice interrupt barge-in."""
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            pygame.mixer.music.stop()

    def process_text(self, text: str) -> str:
        """Processes text through the LLM and returns the text response (no TTS)."""
        logger.info("🧠 Thinking about: %s", text)
        self.messages.append({"role": "user", "content": text})
        
        try:
            # Recursive Agent Loop
            while True:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=self.messages,
                    tools=GIDEON_TOOLS,
                    tool_choice="auto",
                    max_tokens=1500,  # Enough for full essays — long content is sent via Telegram/Docs
                    temperature=0.7,
                )
                
                message = response.choices[0].message
                
                # Check if J.A.R.V.I.S. decided to call a tool
                if message.tool_calls:
                    self.messages.append(message)
                    
                    for tool_call in message.tool_calls:
                        tool_result = execute_tool(tool_call.function.name, tool_call.function.arguments)
                        self.messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "name": tool_call.function.name,
                            "content": tool_result
                        })
                    continue
                
                reply_text = message.content.strip()
                if not reply_text:
                    logger.warning("Gideon produced an empty text response.")
                    return ""
                    
                self.messages.append({"role": "assistant", "content": reply_text})
                logger.info("🗣️ Gideon says: %s", reply_text)
                
                return reply_text
                
        except Exception as e:
            logger.error("Brain error: %s", e)
            return "I'm sorry, sir. I'm having trouble connecting to my cognitive pathways right now."

    def process_and_speak(self, text: str):
        """Called in a background thread by main.py to fetch LLM response and speak it."""
        reply_text = self.process_text(text)
        if reply_text:
            # Mirror the reply to Telegram if a callback is registered
            if self._on_reply:
                try:
                    self._on_reply(reply_text)
                except Exception as e:
                    logger.warning("on_reply callback failed: %s", e)
            self._speak(reply_text)

    def _speak(self, text: str):
        """Generates TTS and plays it blockingly."""
        if self._on_speaking_started:
            self._on_speaking_started()
            
        audio_file = tempfile.mktemp(suffix=".mp3")
        
        # Define the async function to run edge-tts 
        async def generate_speech():
            # 'en-US-ChristopherNeural' is a sleek modern American voice fitting for Gideon
            communicate = edge_tts.Communicate(text, "en-US-ChristopherNeural")
            await communicate.save(audio_file)
            
        # Run it synchronously
        asyncio.run(generate_speech())
        
        # Play the generated audio file
        try:
            pygame.mixer.music.load(audio_file)
            pygame.mixer.music.play()
            
            # Block while playing until audio is finished
            while pygame.mixer.music.get_busy():
                pygame.time.Clock().tick(10)
                
        finally:
            pygame.mixer.music.unload()
            try:
                os.remove(audio_file)
            except OSError:
                pass
                
        # Signal that we are done talking
        if self._on_speaking_ended:
            self._on_speaking_ended()
