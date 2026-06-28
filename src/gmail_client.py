import os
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
    _thread_local = threading.local()

    def __init__(self, credentials_path: str = 'credentials.json', token_path: str = 'token.json') -> None:
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._creds = self._load_credentials()
        self._labels_cache = None
        self._labels_lock = threading.Lock()
        self.email_address = self._get_user_email()

    def _get_user_email(self) -> str:
        try:
            profile = self.service.users().getProfile(userId='me').execute()
            return profile.get('emailAddress', 'unknown')
        except Exception as e:
            logging.error(f"Error fetching user profile: {e}")
            return "unknown"

    @staticmethod
    def _get_body_text(payload: Dict[str, Any]) -> str:
        """
        Recursively extract plain text from a Gmail message payload.
        Fallbacks to text/html (stripped) if text/plain is not found.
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
                        return re.sub(r'<[^>]+>', '', decoded)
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
            return re.sub(r'<[^>]+>', '', html_content).strip()

        return body_text.strip()

    def _load_credentials(self) -> Credentials:
        creds = None
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)

        if not creds:
            env_token = os.getenv(f'GMAIL_TOKEN_{os.path.basename(self.token_path).upper().replace(".", "_")}')
            if env_token:
                try:
                    creds = Credentials.from_authorized_user_info(json.loads(env_token), SCOPES)
                except Exception as e:
                    logging.error(f"Failed to load credentials from env: {e}")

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
                        raise FileNotFoundError(f"Credentials file not found at {self.credentials_path}")
                creds = flow.run_local_server(port=0)

            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        return creds

    @property
    def service(self) -> Any:
        if not hasattr(self._thread_local, "service"):
            self._thread_local.service = build('gmail', 'v1', credentials=self._creds)
        return self._thread_local.service

    def _get_labels(self) -> Dict[str, str]:
        with self._labels_lock:
            if self._labels_cache is None:
                results = self.service.users().labels().list(userId='me').execute()
                labels = results.get('labels', [])
                self._labels_cache = {label['name']: label['id'] for label in labels}
        return self._labels_cache

    @retry_with_backoff()
    def list_unread_messages(self, user_id: str = 'me') -> List[Dict[str, str]]:
        messages = []
        next_page_token = None
        while True:
            results = self.service.users().messages().list(userId=user_id, q='is:unread', pageToken=next_page_token).execute()
            messages.extend(results.get('messages', []))
            next_page_token = results.get('nextPageToken')
            if not next_page_token:
                break
        return messages

    @retry_with_backoff()
    def get_message(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        return self.service.users().messages().get(userId=user_id, id=message_id, format='full').execute()

    @retry_with_backoff()
    def _modify_message_labels(self, message_id: str, add_label_ids: Optional[List[str]] = None, remove_label_ids: Optional[List[str]] = None, user_id: str = 'me') -> Dict[str, Any]:
        body = {'ids': [message_id]}
        if add_label_ids: body['addLabelIds'] = add_label_ids
        if remove_label_ids: body['removeLabelIds'] = remove_label_ids
        return self.service.users().messages().batchModify(userId=user_id, body=body).execute()

    def mark_as_read(self, message_id: str, user_id: str = 'me'):
        return self._modify_message_labels(message_id, remove_label_ids=['UNREAD'], user_id=user_id)

    def move_to_trash(self, message_id: str, user_id: str = 'me'):
        return self.service.users().messages().trash(userId=user_id, id=message_id).execute()

    def archive(self, message_id: str, user_id: str = 'me'):
        return self._modify_message_labels(message_id, remove_label_ids=['INBOX'], user_id=user_id)

    def star(self, message_id: str, user_id: str = 'me'):
        return self._modify_message_labels(message_id, add_label_ids=['STARRED'], user_id=user_id)

    def unstar(self, message_id: str, user_id: str = 'me'):
        return self._modify_message_labels(message_id, remove_label_ids=['STARRED'], user_id=user_id)

    def mark_important(self, message_id: str, user_id: str = 'me'):
        return self._modify_message_labels(message_id, add_label_ids=['IMPORTANT'], user_id=user_id)

    @retry_with_backoff()
    def forward_message(self, message_id: str, to: str, user_id: str = 'me'):
        original_msg = self.get_message(message_id, user_id=user_id)
        body = self._get_body_text(original_msg.get('payload', {})) or original_msg.get('snippet', '')
        subject = 'Fwd: ' + next((h['value'] for h in original_msg.get('payload', {}).get('headers', []) if h['name'].lower() == 'subject'), '(no subject)')

        message = EmailMessage()
        message.set_content(f"Forwarded message content:\n\n{body}\n\n--- Sent by MailAgent ---")
        message['To'] = to
        message['From'] = self.email_address
        message['Subject'] = subject

        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return self.service.users().messages().send(userId=user_id, body={'raw': encoded_message}).execute()

    @retry_with_backoff()
    def send_reply(self, original_message_id: str, subject: str, body: str, user_id: str = 'me'):
        original_msg = self.get_message(original_message_id, user_id=user_id)
        thread_id = original_msg.get('threadId')
        headers = {h['name'].lower(): h['value'] for h in original_msg.get('payload', {}).get('headers', [])}

        reply = EmailMessage()
        reply.set_content(body)
        reply['To'] = headers.get('reply-to', headers.get('from'))
        reply['From'] = self.email_address
        reply['Subject'] = subject
        reply['In-Reply-To'] = headers.get('message-id')
        reply['References'] = f"{headers.get('references', '')} {headers.get('message-id', '')}".strip()

        encoded_message = base64.urlsafe_b64encode(reply.as_bytes()).decode()
        return self.service.users().messages().send(userId=user_id, body={'raw': encoded_message, 'threadId': thread_id}).execute()

    @retry_with_backoff()
    def apply_labels(self, message_id: str, label_ids: Iterable[str], user_id: str = 'me'):
        existing_labels = self._get_labels()
        final_ids = []
        for name in label_ids:
            if name in existing_labels:
                final_ids.append(existing_labels[name])
            elif name in ['INBOX', 'SPAM', 'TRASH', 'UNREAD', 'STARRED', 'IMPORTANT']:
                final_ids.append(name)
            else:
                try:
                    new_label = self.service.users().labels().create(userId=user_id, body={'name': name}).execute()
                    final_ids.append(new_label['id'])
                    with self._labels_lock: self._labels_cache[name] = new_label['id']
                except Exception: pass
        if final_ids:
            return self._modify_message_labels(message_id, add_label_ids=final_ids, user_id=user_id)

class MockGmailClient(GmailClient):
    def __init__(self, credentials_path='credentials.json', token_path='token.json'):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.email_address = f"mock_{os.path.basename(token_path).split('.')[0]}@example.com"
        self._labels_cache = {"INBOX": "INBOX", "UNREAD": "UNREAD"}
        logging.info(f"Mock client for {self.email_address}")

    @property
    def service(self): return None
    def _load_credentials(self): return None
    def list_unread_messages(self, user_id='me'): return [{'id': f'mock_{i}'} for i in range(1, 4)]
    def get_message(self, message_id, user_id='me'):
        return {'id': message_id, 'snippet': 'Mock', 'payload': {'headers': [{'name': 'Subject', 'value': 'Mock'}, {'name': 'From', 'value': 'sender@test.com'}]}}
    def mark_as_read(self, mid, uid='me'): return {}
    def move_to_trash(self, mid, uid='me'): return {}
    def archive(self, mid, uid='me'): return {}
    def star(self, mid, uid='me'): return {}
    def unstar(self, mid, uid='me'): return {}
    def mark_important(self, mid, uid='me'): return {}
    def forward_message(self, mid, to, uid='me'): return {}
    def apply_labels(self, mid, lids, uid='me'): return {}
    def send_reply(self, mid, subj, body, uid='me'): return {}
