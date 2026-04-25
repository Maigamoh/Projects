import os
import logging
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

# If modifying these scopes, delete the file token.json.
SCOPES = [
    'https://www.googleapis.com/auth/calendar',
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/documents',
    'https://www.googleapis.com/auth/drive.file'
]

def get_credentials():
    """
    Authenticates with Google using credentials.json to access Google APIs.
    Saves a token.json file to reuse authorization.
    Returns the initialized Calendar API service object.
    """
    creds = None
    # The file token.json stores the user's access and refresh tokens, and is
    # created automatically when the authorization flow completes for the first time.
    if os.path.exists('token.json'):
        try:
            creds = Credentials.from_authorized_user_file('token.json', SCOPES)
        except Exception as e:
            logger.warning(f"Error reading token.json: {e}")
            creds = None
            
    # If there are no (valid) credentials available, let the user log in.
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                logger.warning(f"Could not refresh token, triggering new login: {e}")
                creds = None
                
        if not creds:
            if not os.path.exists('credentials.json'):
                logger.error("credentials.json not found! Please download it from Google Cloud Console and place it in the project root.")
                return None
                
            try:
                flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
                creds = flow.run_local_server(port=0)
            except Exception as e:
                logger.error(f"Error during OAuth flow: {e}")
                return None
            
        # Save the credentials for the next run
        try:
            with open('token.json', 'w') as token:
                token.write(creds.to_json())
        except Exception as e:
            logger.warning(f"Could not save token.json: {e}")

    return creds

def get_calendar_service():
    """Returns the initialized Calendar API service object."""
    creds = get_credentials()
    if not creds: return None
    try:
        return build('calendar', 'v3', credentials=creds)
    except Exception as e:
        logger.error(f"Failed to build calendar service: {e}")
        return None

def get_gmail_service():
    """Returns the initialized Gmail API service object."""
    creds = get_credentials()
    if not creds: return None
    try:
        return build('gmail', 'v1', credentials=creds)
    except Exception as e:
        logger.error(f"Failed to build gmail service: {e}")
        return None

def get_docs_service():
    """Returns the initialized Docs API service object."""
    creds = get_credentials()
    if not creds: return None
    try:
        return build('docs', 'v1', credentials=creds)
    except Exception as e:
        logger.error(f"Failed to build docs service: {e}")
        return None

def get_drive_service():
    """Returns the initialized Drive API service object."""
    creds = get_credentials()
    if not creds: return None
    try:
        return build('drive', 'v3', credentials=creds)
    except Exception as e:
        logger.error(f"Failed to build drive service: {e}")
        return None
