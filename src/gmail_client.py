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
    Decorator that implements exponential backoff for retrying Google API calls on transient errors.

    Args:
        max_retries (int): Maximum number of retry attempts.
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
    Thread-safe client for interacting with the Gmail API.
    Handles authentication, message retrieval, and various mailbox actions.
    """
    _thread_local = threading.local()

    def __init__(self, credentials_path: str = 'credentials.json', token_path: str = 'token.json') -> None:
        """
        Initialize the GmailClient.

        Args:
            credentials_path (str): Path to the OAuth client secrets JSON file.
            token_path (str): Path to the user's authorized token JSON file.
        """
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._creds = self._load_credentials()
        self._labels_cache = None
        self._labels_lock = threading.Lock()
        self.email_address = self._get_user_email()

    def _get_user_email(self) -> str:
        """
        Fetch the email address of the authenticated user profile.

        Returns:
            str: The user's email address or "unknown" on failure.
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
        Recursively extract plain text from a Gmail message payload.
        Prioritizes text/plain and falls back to text/html with tag stripping.

        Args:
            payload (Dict[str, Any]): Gmail message payload or part.

        Returns:
            str: Extracted and cleaned text content.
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
                    decoded_html = base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
                    html_text += re.sub('<[^<]+?>', '', decoded_html)
                except Exception:
                    pass
            elif mime_type and mime_type.startswith('multipart/'):
                body_text += GmailClient._get_body_text(part)

        return body_text.strip() if body_text.strip() else html_text.strip()

    def _load_credentials(self) -> Credentials:
        """
        Load or refresh OAuth2 credentials. Supports files and environment variables for headless environments.

        Returns:
            Credentials: The authenticated Google OAuth2 credentials.
        """
        creds = None
        # Try loading from token_path
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)

        # Fallback to environment variable for headless environments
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

            # Save the credentials
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())

        return creds

    @property
    def service(self) -> Any:
        """
        Provide a thread-safe Gmail API service instance.

        Returns:
            Any: The Google API discovery service for Gmail.
        """
        if not hasattr(self._thread_local, "service"):
            self._thread_local.service = build('gmail', 'v1', credentials=self._creds)
        return self._thread_local.service

    def _get_labels(self) -> Dict[str, str]:
        """
        Retrieve and cache all available Gmail labels for the user.

        Returns:
            Dict[str, str]: Dictionary mapping label names to their IDs.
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
        List all unread messages in the user's mailbox, handling pagination.

        Args:
            user_id (str): User identifier ('me').

        Returns:
            List[Dict[str, str]]: List of message summaries (containing 'id' and 'threadId').
        """
        with self._labels_lock:
            self._labels_cache = None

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
        Fetch a full Gmail message by its ID.

        Args:
            message_id (str): ID of the message to retrieve.
            user_id (str): User identifier ('me').

        Returns:
            Dict[str, Any]: The full message resource from Gmail API.
        """
        return self.service.users().messages().get(userId=user_id, id=message_id, format='full').execute()

    @retry_with_backoff()
    def _modify_message_labels(self, message_id: str, add_label_ids: Optional[List[str]] = None, remove_label_ids: Optional[List[str]] = None, user_id: str = 'me') -> Dict[str, Any]:
        """
        Internal helper to add or remove labels from a message using the batchModify API.

        Args:
            message_id (str): Message ID to modify.
            add_label_ids (Optional[List[str]]): List of label IDs to add.
            remove_label_ids (Optional[List[str]]): List of label IDs to remove.
            user_id (str): User identifier ('me').

        Returns:
            Dict[str, Any]: API response.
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
        """
        Mark a message as read by removing the 'UNREAD' label.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self._modify_message_labels(message_id, remove_label_ids=['UNREAD'], user_id=user_id)

    @retry_with_backoff()
    def move_to_trash(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Move a message to the trash.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self.service.users().messages().trash(userId=user_id, id=message_id).execute()

    @retry_with_backoff()
    def archive(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Archive a message by removing it from the 'INBOX'.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self._modify_message_labels(message_id, remove_label_ids=['INBOX'], user_id=user_id)

    @retry_with_backoff()
    def star(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Add the 'STARRED' label to a message.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self._modify_message_labels(message_id, add_label_ids=['STARRED'], user_id=user_id)

    @retry_with_backoff()
    def unstar(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Remove the 'STARRED' label from a message.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self._modify_message_labels(message_id, remove_label_ids=['STARRED'], user_id=user_id)

    @retry_with_backoff()
    def mark_important(self, message_id: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Add the 'IMPORTANT' label to a message.

        Args:
            message_id (str): Message ID.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response.
        """
        return self._modify_message_labels(message_id, add_label_ids=['IMPORTANT'], user_id=user_id)

    @retry_with_backoff()
    def forward_message(self, message_id: str, to: str, user_id: str = 'me') -> Dict[str, Any]:
        """
        Forward an email message to a new recipient.

        Args:
            message_id (str): ID of the original message.
            to (str): Recipient email address.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response from the sent message.
        """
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
        """
        Send a reply to an existing email thread.

        Args:
            original_message_id (str): ID of the message being replied to.
            subject (str): Subject for the reply.
            body (str): Body text for the reply.
            user_id (str): User identifier.

        Returns:
            Dict[str, Any]: API response from the sent message.
        """
        original_msg = self.get_message(original_message_id, user_id=user_id)
        thread_id = original_msg.get('threadId')

        headers = {h['name'].lower(): h['value'] for h in original_msg.get('payload', {}).get('headers', [])}
        message_id_header = headers.get('message-id')
        references = headers.get('references', '')

        # Determine the recipient (reply-to or from)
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
        """
        Apply a list of labels to a message. Creates custom labels if they don't exist.

        Args:
            message_id (str): Message ID.
            label_ids (Iterable[str]): Names of the labels to apply.
            user_id (str): User identifier.

        Returns:
            Optional[Dict[str, Any]]: API response or None if no labels were applied.
        """
        existing_label_names = self._get_labels()

        final_label_ids = []
        for label_name in label_ids:
            if label_name in existing_label_names:
                final_label_ids.append(existing_label_names[label_name])
            elif label_name in ['INBOX', 'SPAM', 'TRASH', 'UNREAD', 'STARRED', 'IMPORTANT', 'SENT', 'DRAFT', 'CATEGORY_PERSONAL', 'CATEGORY_SOCIAL', 'CATEGORY_PROMOTIONS', 'CATEGORY_UPDATES', 'CATEGORY_FORUMS']:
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
                        self._labels_cache[label_name] = label_id
                except Exception as e:
                    logging.error(f"Error creating label {label_name}: {e}")

        if not final_label_ids:
            return

        return self._modify_message_labels(message_id, add_label_ids=final_label_ids, user_id=user_id)

class MockGmailClient(GmailClient):
    """
    A mock implementation of GmailClient for testing and demonstration purposes.
    It simulates successful API responses without making real network requests.
    """
    def __init__(self, credentials_path='credentials.json', token_path='token.json'):
        """
        Initialize the MockGmailClient.
        """
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.email_address = f"mock_{os.path.basename(token_path).split('.')[0]}@example.com"
        self._labels_cache = {"INBOX": "INBOX", "UNREAD": "UNREAD", "STARRED": "STARRED", "IMPORTANT": "IMPORTANT"}
        logging.info(f"Initialized MockGmailClient for {self.email_address}")

    @property
    def service(self):
        return None

    def _get_user_email(self):
        return self.email_address

    def _load_credentials(self):
        return None

    def list_unread_messages(self, user_id='me'):
        return [{'id': f'mock_msg_{i}'} for i in range(1, 4)]

    def get_message(self, message_id, user_id='me'):
        return {
            'id': message_id,
            'snippet': 'This is a mock message for dry-run testing.',
            'payload': {
                'headers': [
                    {'name': 'Subject', 'value': 'Mock Email'},
                    {'name': 'From', 'value': 'sender@example.com'}
                ],
                'parts': []
            }
        }

    def mark_as_read(self, message_id, user_id='me'):
        logging.info(f"Mock: Marked {message_id} as read")
        return {}

    def move_to_trash(self, message_id, user_id='me'):
        logging.info(f"Mock: Moved {message_id} to trash")
        return {}

    def archive(self, message_id, user_id='me'):
        logging.info(f"Mock: Archived {message_id}")
        return {}

    def star(self, message_id, user_id='me'):
        logging.info(f"Mock: Starred {message_id}")
        return {}

    def unstar(self, message_id, user_id='me'):
        logging.info(f"Mock: Unstarred {message_id}")
        return {}

    def mark_important(self, message_id, user_id='me'):
        logging.info(f"Mock: Marked {message_id} as important")
        return {}

    def forward_message(self, message_id, to, user_id='me'):
        logging.info(f"Mock: Forwarded {message_id} to {to}")
        return {}

    def send_reply(self, original_message_id, subject, body, user_id='me'):
        logging.info(f"Mock: Replied to {original_message_id}")
        return {}

    def apply_labels(self, message_id, label_ids, user_id='me'):
        logging.info(f"Mock: Applied labels {label_ids} to {message_id}")
        return {}
