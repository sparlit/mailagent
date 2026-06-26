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

# If modifying these scopes, delete the file token.json.
SCOPES = ['https://www.googleapis.com/auth/gmail.modify', 'https://www.googleapis.com/auth/gmail.send']

def retry_with_backoff(max_retries=5):
    """
    Decorator that implements exponential backoff for handling transient API errors.

    Args:
        max_retries: Maximum number of retry attempts.
    """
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
    """
    Client wrapper for interacting with the Gmail API.
    Handles authentication, message retrieval, and mailbox operations.
    """
    _thread_local = threading.local()

    def __init__(self, credentials_path: str = 'credentials.json', token_path: str = 'token.json') -> None:
        """
        Initialize the GmailClient.

        Args:
            credentials_path: Path to the OAuth2 client secret file.
            token_path: Path to the stored user credentials.
        """
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._creds = self._load_credentials()
        self._labels_cache = None
        self._labels_lock = threading.Lock()
        self.email_address = self._get_user_email()

    def _get_user_email(self) -> str:
        """
        Fetch the email address of the authenticated user.

        Returns:
            The user's email address or "unknown".
        """
        try:
            profile = self.service.users().getProfile(userId='me').execute()
            email = profile.get('emailAddress')
            if not email:
                logging.warning("User profile fetched but emailAddress is missing.")
                return "unknown"
            return email
        except Exception as e:
            logging.error(f"Error fetching user profile: {e}")
            return "unknown"

    @staticmethod
    def _get_body_text(payload: Dict[str, Any]) -> str:
        """
        Extract text content from a Gmail message payload.
        Handles nested parts, preferring text/plain and stripping text/html.

        Args:
            payload: The message payload from the Gmail API response.

        Returns:
            Extracted and cleaned text content.
        """
        parts = payload.get('parts', [])

        if not parts:
            mime_type = payload.get('mimeType')
            data = payload.get('body', {}).get('data', '')
            if data:
                try:
                    decoded = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                    if mime_type == 'text/html':
                        return re.sub('<[^<]+?>', '', decoded).strip()
                    return decoded
                except Exception:
                    pass
            return ""

        body_text = ""
        html_text = ""

        def process_parts(parts_list):
            nonlocal body_text, html_text
            for part in parts_list:
                mime_type = part.get('mimeType', '')
                data = part.get('body', {}).get('data', '')

                if mime_type == 'text/plain' and data:
                    try:
                        body_text += base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                    except Exception:
                        pass
                elif mime_type == 'text/html' and data:
                    try:
                        decoded_html = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                        html_text += re.sub('<[^<]+?>', '', decoded_html)
                    except Exception:
                        pass
                elif part.get('parts'):
                    process_parts(part.get('parts'))

        process_parts(parts)

        result = body_text.strip()
        if not result:
            result = html_text.strip()

        return result

    def _load_credentials(self) -> Credentials:
        """
        Load or refresh OAuth2 credentials. Supports environment variable fallbacks.

        Returns:
            Valid OAuth2 Credentials.
        """
        creds = None
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)

        if not creds:
            env_token = os.getenv(f'GMAIL_TOKEN_{os.path.basename(self.token_path).upper().replace(".", "_")}')
            if env_token:
                try:
                    token_data = json.loads(env_token)
                    creds = Credentials.from_authorized_user_info(token_data, SCOPES)
                    logging.info(f"Loaded credentials from environment for {self.token_path}")
                except Exception as e:
                    logging.error(f"Failed to load credentials from environment: {e}")

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                creds_data = None
                if os.path.exists(self.credentials_path):
                    flow = InstalledAppFlow.from_client_secrets_file(
                        self.credentials_path, SCOPES)
                else:
                    env_creds = os.getenv(f'GMAIL_CREDENTIALS_{os.path.basename(self.credentials_path).upper().replace(".", "_")}')
                    if env_creds:
                        try:
                            creds_data = json.loads(env_creds)
                            flow = InstalledAppFlow.from_client_config(creds_data, SCOPES)
                            logging.info(f"Loaded credentials from environment for {self.credentials_path}")
                        except Exception as e:
                            logging.error(f"Failed to load credentials from environment: {e}")
                            raise FileNotFoundError(f"Credentials file not found at {self.credentials_path} and environment fallback failed.")
                    else:
                        raise FileNotFoundError(f"Credentials file not found at {self.credentials_path}")

                creds = flow.run_local_server(port=0)

            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())

        return creds

    @property
    def service(self) -> Any:
        """
        Thread-safe access to the Gmail API service instance.
        """
        if not hasattr(self._thread_local, "service"):
            try:
                self._thread_local.service = build('gmail', 'v1', credentials=self._creds)
            except Exception as e:
                logging.error(f"Failed to build Gmail service: {e}")
                raise
        return self._thread_local.service

    def _get_labels(self) -> Dict[str, str]:
        """
        Retrieve and cache user labels from Gmail.

        Returns:
            Dictionary mapping label names to their internal Gmail IDs.
        """
        with self._labels_lock:
            if self._labels_cache is None:
                results = self.service.users().labels().list(userId='me').execute()
                labels = results.get('labels', [])
                self._labels_cache = {label['name']: label['id'] for label in labels}
        return self._labels_cache

    @retry_with_backoff()
    def list_unread_messages(self, user_id: str = 'me') -> List[Dict[str, str]]:
        """
        List all messages marked as unread in the user's inbox.

        Args:
            user_id: Gmail user identifier.

        Returns:
            A list of message summaries.
        """
        messages = []
        next_page_token = None

        while True:
            results = self.service.users().messages().list(
                userId=user_id,
                q='is:unread',
                pageToken=next_page_token
            ).execute()

            messages.extend(results.get('messages', []))
            next_page_token = results.get('nextPageToken')

            if not next_page_token:
                break

        return messages

    @retry_with_backoff()
    def get_message(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Retrieve full details for a specific message.

        Args:
            message_id: ID of the message.
            user_id: Gmail user identifier.

        Returns:
            The full message resource object.
        """
        return self.service.users().messages().get(userId=user_id, id=message_id, format='full').execute()

    @retry_with_backoff()
    def _modify_message_labels(self, message_id: str, add_label_ids: Optional[List[str]] = None, remove_label_ids: Optional[List[str]] = None, user_id: str = 'me') -> Dict[str, Any]:
        """
        Internal helper for modifying labels using the batchModify endpoint.
        """
        body = {'ids': [message_id]}
        if add_label_ids:
            body['addLabelIds'] = add_label_ids
        if remove_label_ids:
            body['removeLabelIds'] = remove_label_ids

        return self.service.users().messages().batchModify(
            userId=user_id,
            body=body
        ).execute()

    @retry_with_backoff()
    def mark_as_read(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Mark a message as read."""
        return self._modify_message_labels(message_id, remove_label_ids=['UNREAD'], user_id=user_id)

    @retry_with_backoff()
    def move_to_trash(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Move a message to the trash."""
        return self.service.users().messages().trash(userId=user_id, id=message_id).execute()

    @retry_with_backoff()
    def archive(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Archive a message by removing it from the inbox."""
        return self._modify_message_labels(message_id, remove_label_ids=['INBOX'], user_id=user_id)

    @retry_with_backoff()
    def star(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Star a message."""
        return self._modify_message_labels(message_id, add_label_ids=['STARRED'], user_id=user_id)

    @retry_with_backoff()
    def unstar(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Unstar a message."""
        return self._modify_message_labels(message_id, remove_label_ids=['STARRED'], user_id=user_id)

    @retry_with_backoff()
    def mark_important(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """Mark a message as important."""
        return self._modify_message_labels(message_id, add_label_ids=['IMPORTANT'], user_id=user_id)

    @retry_with_backoff()
    def forward_message(self, message_id: str, to: str, user_id: str = 'me') -> Dict[str, Any]:
        """Forward a message content to a new recipient."""
        original_msg = self.get_message(message_id, user_id=user_id)
        body = self._get_body_text(original_msg.get('payload', {}))
        if not body:
            body = original_msg.get('snippet', '')

        subject = 'Fwd: (no subject)'
        for header in original_msg.get('payload', {}).get('headers', []):
            if header['name'].lower() == 'subject':
                subject = 'Fwd: ' + header['value']
                break

        message = EmailMessage()
        message.set_content(f"Forwarded message content:\n\n{body}\n\n--- Sent by MailAgent ---")
        message['To'] = to
        message['From'] = self.email_address
        message['Subject'] = subject

        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return self.service.users().messages().send(userId=user_id, body={'raw': encoded_message}).execute()

    @retry_with_backoff()
    def send_reply(self, original_message_id: str, subject: str, body: str, user_id: str = 'me') -> Dict[str, Any]:
        """Send a reply while maintaining the thread context."""
        original_msg = self.get_message(original_message_id, user_id=user_id)
        thread_id = original_msg.get('threadId')

        headers = {h['name'].lower(): h['value'] for h in original_msg.get('payload', {}).get('headers', [])}
        message_id_header = headers.get('message-id')
        references = headers.get('references', '')
        to = headers.get('reply-to', headers.get('from'))

        reply = EmailMessage()
        reply.set_content(body)
        reply['To'] = to
        reply['From'] = self.email_address
        reply['Subject'] = subject
        reply['In-Reply-To'] = message_id_header
        reply['References'] = f"{references} {message_id_header}".strip()

        encoded_message = base64.urlsafe_b64encode(reply.as_bytes()).decode()
        return self.service.users().messages().send(
            userId=user_id,
            body={
                'raw': encoded_message,
                'threadId': thread_id
            }
        ).execute()

    @retry_with_backoff()
    def apply_labels(self, message_id: str, label_ids: Iterable[str], user_id: str = 'me') -> Optional[Dict[str, Any]]:
        """Apply one or more labels to a message. Creates custom labels if needed."""
        existing_label_names = self._get_labels()
        final_label_ids = []

        for label_name in label_ids:
            if label_name in existing_label_names:
                final_label_ids.append(existing_label_names[label_name])
            elif label_name in ['INBOX', 'SPAM', 'TRASH', 'UNREAD', 'STARRED', 'IMPORTANT']:
                final_label_ids.append(label_name)
            else:
                try:
                    new_label = self.service.users().labels().create(
                        userId=user_id,
                        body={'name': label_name}
                    ).execute()
                    label_id = new_label['id']
                    final_label_ids.append(label_id)
                    with self._labels_lock:
                        if self._labels_cache is not None:
                            self._labels_cache[label_name] = label_id
                except Exception as e:
                    logging.error(f"Error creating label {label_name}: {e}")

        if not final_label_ids:
            return

        return self._modify_message_labels(message_id, add_label_ids=final_label_ids, user_id=user_id)

class MockGmailClient(GmailClient):
    """Mock implementation of the Gmail client for testing purposes."""
    def __init__(self, credentials_path='credentials.json', token_path='token.json'):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.email_address = f"mock_{os.path.basename(token_path).split('.')[0]}@example.com"
        self._labels_cache = {"INBOX": "INBOX", "UNREAD": "UNREAD", "STARRED": "STARRED", "IMPORTANT": "IMPORTANT"}
        logging.info(f"Initialized MockGmailClient for {self.email_address}")

    @property
    def service(self): return None

    def _get_user_email(self): return self.email_address
    def _load_credentials(self): return None

    def list_unread_messages(self, user_id='me'):
        return [{'id': f'mock_msg_{i}'} for i in range(1, 4)]

    def get_message(self, message_id, user_id='me'):
        return {
            'id': message_id,
            'snippet': 'This is a mock message for testing.',
            'payload': {
                'headers': [
                    {'name': 'Subject', 'value': 'Mock Email'},
                    {'name': 'From', 'value': 'sender@example.com'}
                ],
                'parts': []
            }
        }

    def mark_as_read(self, message_id, user_id='me'): return {}
    def move_to_trash(self, message_id, user_id='me'): return {}
    def archive(self, message_id, user_id='me'): return {}
    def star(self, message_id, user_id='me'): return {}
    def unstar(self, message_id, user_id='me'): return {}
    def mark_important(self, message_id, user_id='me'): return {}
    def forward_message(self, message_id, to, user_id='me'): return {}
    def send_reply(self, msg_id, subject, body, user_id='me'): return {}
    def apply_labels(self, message_id, label_ids, user_id='me'): return {}
