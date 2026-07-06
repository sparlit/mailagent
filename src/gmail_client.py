import os
import os.path
import re
import time
import random
import threading
import logging
import json
import base64
from email.message import EmailMessage
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from typing import List, Optional, Iterable, Dict, Any, Union

__all__ = ['GmailClient', 'MockGmailClient']

SCOPES = ['https://www.googleapis.com/auth/gmail.modify', 'https://www.googleapis.com/auth/gmail.send']

def retry_with_backoff(max_retries=5):
    """Decorator to retry API calls with exponential backoff."""
    def decorator(func):
        def wrapper(*args, **kwargs):
            retries = 0
            while retries < max_retries:
                try:
                    return func(*args, **kwargs)
                except HttpError as error:
                    if error.resp.status in [429, 500, 502, 503, 504]:
                        wait_time = (2 ** retries) + random.random()
                        logging.warning(f"Retry {retries + 1}/{max_retries} after {wait_time:.2f}s due to error: {error}")
                        time.sleep(wait_time)
                        retries += 1
                    else:
                        raise
            return func(*args, **kwargs)
        return wrapper
    return decorator

class GmailClient:
    """Industrial-grade Gmail client using official Google API."""
    _thread_local = threading.local()

    def __init__(self, credentials_path: str = 'credentials.json', token_path: str = 'token.json') -> None:
        """Initialize GmailClient with OAuth credentials."""
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._creds = self._load_credentials()
        self._labels_cache = None
        self._labels_lock = threading.Lock()
        self.email_address = self._get_user_email()

    def _get_user_email(self) -> str:
        """Fetch the authenticated user's email address."""
        try:
            profile = self.service.users().getProfile(userId='me').execute()
            return profile.get('emailAddress', 'unknown')
        except Exception as e:
            logging.error(f"Error fetching user profile: {e}")
            return "unknown"

    @staticmethod
    def _get_body_text(payload: Dict[str, Any]) -> str:
        """
        Recursively extract plain text from Gmail message payload.
        Fallbacks to stripped HTML if no plain text is found.
        """
        body_text = ""
        html_content = ""
        parts = payload.get('parts', [])

        if not parts:
            mime_type = payload.get('mimeType')
            data = payload.get('body', {}).get('data', '')
            if data:
                try:
                    decoded = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                    if mime_type == 'text/plain':
                        return decoded
                    elif mime_type == 'text/html':
                        return re.sub('<[^<]+?>', '', decoded)
                except Exception:
                    pass
            return ""

        for part in parts:
            mime_type = part.get('mimeType')
            data = part.get('body', {}).get('data', '')

            if mime_type == 'text/plain' and data:
                try:
                    body_text += base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                except Exception:
                    pass
            elif mime_type == 'text/html' and data:
                try:
                    html_content += base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                except Exception:
                    pass
            elif mime_type and mime_type.startswith('multipart/'):
                body_text += GmailClient._get_body_text(part)

        if not body_text.strip() and html_content.strip():
            return re.sub('<[^<]+?>', '', html_content)

        return body_text

    def _load_credentials(self) -> Credentials:
        """Load OAuth2 credentials from file or environment."""
        creds = None
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)

        if not creds:
            env_token = os.getenv(f'GMAIL_TOKEN_{os.path.basename(self.token_path).upper().replace(".", "_")}')
            if env_token:
                try:
                    creds = Credentials.from_authorized_user_info(json.loads(env_token), SCOPES)
                except Exception as e:
                    logging.error(f"Failed to load credentials from environment: {e}")

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if os.path.exists(self.credentials_path):
                    flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, SCOPES)
                else:
                    env_creds = os.getenv(f'GMAIL_CREDENTIALS_{os.path.basename(self.credentials_path).upper().replace(".", "_")}')
                    if env_creds:
                        flow = InstalledAppFlow.from_client_config(json.loads(env_creds), SCOPES)
                    else:
                        raise FileNotFoundError(f"Credentials not found at {self.credentials_path}")
                creds = flow.run_local_server(port=0)

            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        return creds

    @property
    def service(self) -> Any:
        """Thread-safe Gmail API service object."""
        if not hasattr(self._thread_local, "service"):
            self._thread_local.service = build('gmail', 'v1', credentials=self._creds)
        return self._thread_local.service

    def _get_labels(self) -> Dict[str, str]:
        """Fetch and cache Gmail labels."""
        with self._labels_lock:
            if self._labels_cache is None:
                results = self.service.users().labels().list(userId='me').execute()
                self._labels_cache = {label['name']: label['id'] for label in results.get('labels', [])}
        return self._labels_cache

    @retry_with_backoff()
    def list_unread_messages(self, user_id: str = 'me') -> List[Dict[str, str]]:
        """List unread messages, handling pagination."""
        messages = []
        next_page_token = None
        while True:
            results = self.service.users().messages().list(
                userId=user_id, q='is:unread', pageToken=next_page_token
            ).execute()
            messages.extend(results.get('messages', []))
            next_page_token = results.get('nextPageToken')
            if not next_page_token:
                break
        return messages

    @retry_with_backoff()
    def get_message(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Fetch full message details."""
        return self.service.users().messages().get(userId=user_id, id=message_id, format='full').execute()

    @retry_with_backoff()
    def _modify_message_labels(self, message_id: str, add_label_ids: Optional[List[str]] = None, remove_label_ids: Optional[List[str]] = None, user_id: str = 'me') -> Dict[str, Any]:
        """Modify labels for a single message."""
        body = {'ids': [message_id]}
        if add_label_ids: body['addLabelIds'] = add_label_ids
        if remove_label_ids: body['removeLabelIds'] = remove_label_ids
        return self.service.users().messages().batchModify(userId=user_id, body=body).execute()

    def mark_as_read(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Remove UNREAD label."""
        return self._modify_message_labels(message_id, remove_label_ids=['UNREAD'], user_id=user_id)

    def move_to_trash(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Move message to trash."""
        return self.service.users().messages().trash(userId=user_id, id=message_id).execute()

    def archive(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Remove INBOX label."""
        return self._modify_message_labels(message_id, remove_label_ids=['INBOX'], user_id=user_id)

    def star(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Add STARRED label."""
        return self._modify_message_labels(message_id, add_label_ids=['STARRED'], user_id=user_id)

    def unstar(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Remove STARRED label."""
        return self._modify_message_labels(message_id, remove_label_ids=['STARRED'], user_id=user_id)

    def mark_important(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Add IMPORTANT label."""
        return self._modify_message_labels(message_id, add_label_ids=['IMPORTANT'], user_id=user_id)

    @retry_with_backoff()
    def forward_message(self, message_id: str, to: str, user_id: str = 'me') -> Dict[str, Any]:
        """Forward a message to another email address."""
        original_msg = self.get_message(message_id, user_id=user_id)
        body = self._get_body_text(original_msg.get('payload', {})) or original_msg.get('snippet', '')
        subject = 'Fwd: ' + next((h['value'] for h in original_msg['payload']['headers'] if h['name'].lower() == 'subject'), '(no subject)')

        message = EmailMessage()
        message.set_content(f"Forwarded message content:\n\n{body}\n\n--- Sent by MailAgent ---")
        message['To'] = to
        message['From'] = self.email_address
        message['Subject'] = subject

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return self.service.users().messages().send(userId=user_id, body={'raw': raw}).execute()

    @retry_with_backoff()
    def send_reply(self, original_message_id: str, subject: str, body: str, user_id: str = 'me') -> Dict[str, Any]:
        """Send a reply to an existing message thread."""
        original_msg = self.get_message(original_message_id, user_id=user_id)
        headers = {h['name'].lower(): h['value'] for h in original_msg['payload']['headers']}

        reply = EmailMessage()
        reply.set_content(body)
        reply['To'] = headers.get('reply-to', headers.get('from'))
        reply['From'] = self.email_address
        reply['Subject'] = subject
        reply['In-Reply-To'] = headers.get('message-id')
        reply['References'] = (headers.get('references', '') + ' ' + headers.get('message-id', '')).strip()

        raw = base64.urlsafe_b64encode(reply.as_bytes()).decode()
        return self.service.users().messages().send(userId=user_id, body={'raw': raw, 'threadId': original_msg['threadId']}).execute()

    def apply_labels(self, message_id: str, label_ids: Iterable[str], user_id: str = 'me') -> Optional[Dict[str, Any]]:
        """Apply multiple labels, creating them if necessary."""
        existing = self._get_labels()
        final_ids = []
        for name in label_ids:
            if name in existing: final_ids.append(existing[name])
            elif name in ['INBOX', 'UNREAD', 'STARRED', 'IMPORTANT']: final_ids.append(name)
            else:
                try:
                    new_label = self.service.users().labels().create(userId=user_id, body={'name': name}).execute()
                    final_ids.append(new_label['id'])
                    with self._labels_lock: self._labels_cache[name] = new_label['id']
                except Exception: pass

        if not final_ids: return None
        return self._modify_message_labels(message_id, add_label_ids=final_ids, user_id=user_id)

class MockGmailClient(GmailClient):
    """Mock client for simulation and testing."""
    def __init__(self, credentials_path='credentials.json', token_path='token.json'):
        self.email_address = f"mock_{os.path.basename(token_path).split('.')[0]}@example.com"
    @property
    def service(self): return None
    def _get_user_email(self): return self.email_address
    def _load_credentials(self): return None
    def list_unread_messages(self, user_id='me'): return [{'id': f'mock_msg_{i}'} for i in range(1, 4)]
    def get_message(self, message_id, user_id='me'):
        return {'id': message_id, 'snippet': 'Mock snippet', 'payload': {'headers': [{'name': 'Subject', 'value': 'Mock'}, {'name': 'From', 'value': 'mock@test.com'}], 'parts': []}, 'threadId': 'mock_thread'}
    def mark_as_read(self, *args, **kwargs): return {}
    def move_to_trash(self, *args, **kwargs): return {}
    def archive(self, *args, **kwargs): return {}
    def star(self, *args, **kwargs): return {}
    def unstar(self, *args, **kwargs): return {}
    def mark_important(self, *args, **kwargs): return {}
    def forward_message(self, *args, **kwargs): return {}
    def apply_labels(self, *args, **kwargs): return {}
    def send_reply(self, *args, **kwargs): return {}
