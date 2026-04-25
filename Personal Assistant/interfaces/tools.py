import json
import datetime
import logging
import base64
import requests
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

# ── 1. The Tool Definitions (JSON Schemas for the LLM) ──────────────

GIDEON_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "Get the current time and date in the user's local timezone.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the current weather for a specific location.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "The city or region, e.g., 'San Francisco, CA' or 'London, UK'"
                    }
                },
                "required": ["location"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_calendar_events",
            "description": "Fetch upcoming events from the user's Google Calendar for today and tomorrow.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_calendar_event",
            "description": "Create a new event in the user's Google Calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "The title of the event."
                    },
                    "date": {
                        "type": "string",
                        "description": "The date in YYYY-MM-DD format (e.g. '2026-04-08')."
                    },
                    "time": {
                        "type": "string",
                        "description": "The start time in 24-hour format HH:MM (e.g. '15:00')."
                    },
                    "duration_minutes": {
                        "type": "integer",
                        "description": "Duration in minutes. Default is 60."
                    }
                },
                "required": ["summary", "date", "time"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_document",
            "description": "Create a new Google Document.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "The title of the new document."
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_emails",
            "description": "Fetch the user's latest unread emails from Gmail.",
            "parameters": {
                "type": "object",
                "properties": {
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum number of emails to retrieve. Default is 5."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Send an email via the user's Gmail.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {
                        "type": "string",
                        "description": "The recipient's email address."
                    },
                    "subject": {
                        "type": "string",
                        "description": "The subject of the email."
                    },
                    "body": {
                        "type": "string",
                        "description": "The body content of the email."
                    }
                },
                "required": ["to", "subject", "body"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the internet using DuckDuckGo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query."
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_telegram_message",
            "description": "Send a text message directly to the user's Telegram chat. Use this to push essay content, document links, summaries, or any text to the user on their phone.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {
                        "type": "string",
                        "description": "The message text to send to the user via Telegram."
                    }
                },
                "required": ["message"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_to_document",
            "description": "Write or append text content into an existing Google Document by its ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "document_id": {
                        "type": "string",
                        "description": "The Google Docs document ID (from the URL: docs.google.com/document/d/DOCUMENT_ID/edit)."
                    },
                    "content": {
                        "type": "string",
                        "description": "The text content to write into the document."
                    }
                },
                "required": ["document_id", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_drive_files",
            "description": "List recent files from the user's Google Drive, with name and link.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Optional search term to filter files by name."
                    }
                },
                "required": []
            }
        }
    }
]

# ── 2. The Python Tool Implementations ──────────────────────────────

# Module-level Telegram callback — set by main.py after bot is created
_telegram_callback = None

def set_telegram_callback(fn):
    """Register the push_to_user function so send_telegram_message can use it."""
    global _telegram_callback
    _telegram_callback = fn

def get_current_time() -> str:
    """Returns the computer's current local date and time."""
    now = datetime.datetime.now()
    return f"The current date and time is {now.strftime('%A, %B %d, %Y at %I:%M %p')}."

def get_weather(location: str) -> str:
    """Fetches real-time weather via Open-Meteo (no API key required)."""
    try:
        # Step 1: Geocode the city name to lat/lon
        geo_resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": location, "count": 1, "language": "en", "format": "json"},
            timeout=10
        )
        geo_data = geo_resp.json()
        if not geo_data.get("results"):
            return f"Could not find weather for '{location}'. Please provide a more specific city name."
        
        place = geo_data["results"][0]
        lat, lon = place["latitude"], place["longitude"]
        city_name = place.get("name", location)
        country = place.get("country", "")
        
        # Step 2: Fetch weather using the coordinates
        weather_resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat, "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                "temperature_unit": "celsius",
                "wind_speed_unit": "kmh",
                "forecast_days": 1
            },
            timeout=10
        )
        w = weather_resp.json().get("current", {})
        
        wmo_codes = {
            0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
            45: "Foggy", 51: "Light drizzle", 61: "Light rain", 63: "Moderate rain",
            71: "Light snow", 80: "Rain showers", 95: "Thunderstorm"
        }
        code = w.get("weather_code", 0)
        condition = wmo_codes.get(code, f"Weather code {code}")
        temp_c = w.get("temperature_2m", "N/A")
        temp_f = round(temp_c * 9/5 + 32, 1) if isinstance(temp_c, (int, float)) else "N/A"
        humidity = w.get("relative_humidity_2m", "N/A")
        wind = w.get("wind_speed_10m", "N/A")
        
        return json.dumps({
            "location": f"{city_name}, {country}",
            "temperature": f"{temp_c}°C ({temp_f}°F)",
            "condition": condition,
            "humidity": f"{humidity}%",
            "wind_speed": f"{wind} km/h"
        })
    except Exception as e:
        logger.error(f"Weather fetch error: {e}")
        return f"Error fetching weather for '{location}': {e}"

def get_calendar_events() -> str:
    """Pulls the next 10 events from the user's Google Calendar."""
    from interfaces.google_services import get_calendar_service
    
    service = get_calendar_service()
    if not service:
        return "Error: Could not connect to Google Calendar. Have you logged in and provided credentials.json?"
        
    try:
        now = datetime.datetime.utcnow().isoformat() + 'Z'  # 'Z' indicates UTC time
        events_result = service.events().list(
            calendarId='primary', timeMin=now,
            maxResults=10, singleEvents=True,
            orderBy='startTime'
        ).execute()
        events = events_result.get('items', [])

        if not events:
            return "You have no upcoming events in your calendar."

        # Format events into a simple list for the LLM
        schedule = []
        for event in events:
            start = event['start'].get('dateTime', event['start'].get('date'))
            # Simplify datetime string
            start_clean = start.split('T')[0] if 'T' in start else start
            if 'T' in start:
                start_clean = start.replace('T', ' ').split('-')[0] # rough clean
                
            summary = event.get('summary', 'Untitled Event')
            schedule.append(f"[{start_clean}] {summary}")
            
        return "Upcoming calendar events:\n" + "\n".join(schedule)
        
    except Exception as e:
        logger.error(f"Google Calendar fetch error: {e}")
        return f"Error fetching calendar: {e}"

def create_calendar_event(summary: str, date_str: str, time_str: str, duration_minutes: int = 60) -> str:
    """Creates an event in the user's Google Calendar."""
    from interfaces.google_services import get_calendar_service
    
    service = get_calendar_service()
    if not service:
        return "Error: Could not connect to Google Calendar. Have you logged in and provided credentials.json?"
        
    try:
        start_dt = datetime.datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
        end_dt = start_dt + datetime.timedelta(minutes=duration_minutes)
        
        start_iso = start_dt.astimezone().isoformat()
        end_iso = end_dt.astimezone().isoformat()

        event = {
          'summary': summary,
          'start': {'dateTime': start_iso},
          'end': {'dateTime': end_iso},
        }

        created_event = service.events().insert(calendarId='primary', body=event).execute()
        return f"Successfully created event '{summary}' on {date_str} at {time_str}."
        
    except Exception as e:
        logger.error(f"Error creating calendar event: {e}")
        return f"Error creating event (Make sure you gave a valid date and time format): {e}"

def search_web(query: str) -> str:
    """Searches the internet using DuckDuckGo and returns top results."""
    try:
        from ddgs import DDGS
        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=4):
                results.append(f"[{r['title']}]\n{r['body']}\nSource: {r['href']}")
        if not results:
            return f"No results found for '{query}'."
        return f"Web search results for '{query}':\n\n" + "\n\n---\n\n".join(results)
    except Exception as e:
        logger.error(f"Web search error: {e}")
        return f"Error during web search: {e}"

def read_emails(max_results: int = 5) -> str:
    """Fetches the latest unread emails from Gmail."""
    from interfaces.google_services import get_gmail_service
    service = get_gmail_service()
    if not service:
        return "Error: Could not connect to Gmail. Please re-authenticate."
    try:
        msgs = service.users().messages().list(
            userId='me', labelIds=['INBOX', 'UNREAD'], maxResults=max_results
        ).execute().get('messages', [])
        if not msgs:
            return "You have no unread emails in your inbox."
        summaries = []
        for m in msgs:
            detail = service.users().messages().get(userId='me', id=m['id'], format='metadata',
                metadataHeaders=['Subject', 'From']).execute()
            headers = {h['name']: h['value'] for h in detail.get('payload', {}).get('headers', [])}
            summaries.append(f"From: {headers.get('From', 'Unknown')}\nSubject: {headers.get('Subject', '(no subject)')}")
        return f"Latest {len(summaries)} unread email(s):\n\n" + "\n\n---\n\n".join(summaries)
    except Exception as e:
        logger.error(f"Gmail read error: {e}")
        return f"Error reading emails: {e}"

def send_email(to: str, subject: str, body: str) -> str:
    """Sends an email via Gmail."""
    from interfaces.google_services import get_gmail_service
    service = get_gmail_service()
    if not service:
        return "Error: Could not connect to Gmail. Please re-authenticate."
    try:
        mime_msg = MIMEText(body)
        mime_msg['to'] = to
        mime_msg['subject'] = subject
        raw = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode()
        service.users().messages().send(userId='me', body={'raw': raw}).execute()
        return f"Email successfully sent to {to} with subject '{subject}'."
    except Exception as e:
        logger.error(f"Gmail send error: {e}")
        return f"Error sending email: {e}"

def create_document(title: str) -> str:
    """Creates a new blank Google Document and returns its URL."""
    from interfaces.google_services import get_docs_service
    service = get_docs_service()
    if not service:
        return "Error: Could not connect to Google Docs. Please re-authenticate."
    try:
        doc = service.documents().create(body={'title': title}).execute()
        doc_id = doc['documentId']
        url = f"https://docs.google.com/document/d/{doc_id}/edit"
        return f"Google Doc created successfully!\nTitle: '{title}'\nURL: {url}"
    except Exception as e:
        logger.error(f"Google Docs create error: {e}")
        return f"Error creating document: {e}"

def send_telegram_message(message: str) -> str:
    """Sends a text message to the user's Telegram chat."""
    if not _telegram_callback:
        return "Error: Telegram callback not configured. Cannot push messages."
    try:
        _telegram_callback(message)
        return "Message successfully sent to Telegram."
    except Exception as e:
        logger.error(f"Telegram push error: {e}")
        return f"Error sending Telegram message: {e}"

def write_to_document(document_id: str, content: str) -> str:
    """Writes/appends text content to an existing Google Document."""
    from interfaces.google_services import get_docs_service
    service = get_docs_service()
    if not service:
        return "Error: Could not connect to Google Docs. Please re-authenticate."
    try:
        requests_body = [
            {
                'insertText': {
                    'location': {'index': 1},
                    'text': content
                }
            }
        ]
        service.documents().batchUpdate(
            documentId=document_id,
            body={'requests': requests_body}
        ).execute()
        url = f"https://docs.google.com/document/d/{document_id}/edit"
        return f"Content successfully written to document. You can view it at: {url}"
    except Exception as e:
        logger.error(f"Google Docs write error: {e}")
        return f"Error writing to document: {e}"

def list_drive_files(query: str = "") -> str:
    """Lists recent files from the user's Google Drive."""
    from interfaces.google_services import get_drive_service
    service = get_drive_service()
    if not service:
        return "Error: Could not connect to Google Drive. Please re-authenticate."
    try:
        q = f"name contains '{query}'" if query else "trashed = false"
        results = service.files().list(
            q=q,
            pageSize=10,
            fields="files(id, name, mimeType, webViewLink)"
        ).execute()
        files = results.get('files', [])
        if not files:
            return "No files found in your Google Drive."
        file_list = []
        for f in files:
            file_list.append(f"📄 {f['name']}\n   Link: {f.get('webViewLink', 'N/A')}")
        return f"Files in your Google Drive:\n\n" + "\n\n".join(file_list)
    except Exception as e:
        logger.error(f"Google Drive list error: {e}")
        return f"Error listing Drive files: {e}"


# ── 3. The Tool Dispatcher ──────────────────────────────────────────

def execute_tool(func_name: str, arguments_json: str) -> str:
    """
    Parses the LLM's requested arguments and calls the corresponding Python function.
    Returns the stringified physical result.
    """
    logger.info(f"⚙️ Executing tool: {func_name} with args: {arguments_json}")
    
    try:
        args = json.loads(arguments_json) if arguments_json else {}
        
        if func_name == "get_current_time":
            return get_current_time()
            
        elif func_name == "get_weather":
            location = args.get("location", "Unknown Location")
            return get_weather(location)
            
        elif func_name == "get_calendar_events":
            return get_calendar_events()
            
        elif func_name == "create_calendar_event":
            return create_calendar_event(
                args.get("summary", "New Event"),
                args.get("date", ""),
                args.get("time", ""),
                args.get("duration_minutes", 60)
            )
            
        elif func_name == "search_web":
            return search_web(args.get("query", ""))

        elif func_name == "read_emails":
            return read_emails(args.get("max_results", 5))

        elif func_name == "send_email":
            return send_email(
                args.get("to", ""),
                args.get("subject", ""),
                args.get("body", "")
            )

        elif func_name == "create_document":
            return create_document(args.get("title", "New Document"))

        elif func_name == "send_telegram_message":
            return send_telegram_message(args.get("message", ""))

        elif func_name == "write_to_document":
            return write_to_document(
                args.get("document_id", ""),
                args.get("content", "")
            )

        elif func_name == "list_drive_files":
            return list_drive_files(args.get("query", ""))

        else:
            return f"Error: Unknown tool function '{func_name}'."
            
    except Exception as e:
        logger.error(f"Error executing tool {func_name}: {e}")
        return f"Error executing tool: {str(e)}"
