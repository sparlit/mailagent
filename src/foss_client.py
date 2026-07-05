import imaplib
import smtplib
import email
from email.mime.text import MIMEText
from email.header import decode_header
import logging
import re
from typing import List, Dict, Any, Optional, Iterable

class FossMailClient:
    def __init__(self, host: str, port: int, user: str, password: str, ssl: bool = True):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ssl = ssl
        self.email_address = user
        self._imap = None

    def _get_imap(self):
        if self._imap is None:
            if self.ssl:
                self._imap = imaplib.IMAP4_SSL(self.host)
            else:
                self._imap = imaplib.IMAP4(self.host)
            self._imap.login(self.user, self.password)
        return self._imap

    def list_unread_messages(self) -> List[Dict[str, str]]:
        imap = self._get_imap()
        imap.select('INBOX')
        status, response = imap.search(None, 'UNSEEN')
        if status != 'OK':
            return []

        messages = []
        for num in response[0].split():
            messages.append({'id': num.decode()})
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        imap = self._get_imap()
        status, response = imap.fetch(message_id, '(RFC822)')
        if status != 'OK':
            return {}

        raw_email = response[0][1]
        msg = email.message_from_bytes(raw_email)

        headers = []
        for name, value in msg.items():
            headers.append({'name': name, 'value': value})

        snippet = ""
        body_text = ""
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                if content_type == 'text/plain':
                    body_text = part.get_payload(decode=True).decode(errors='ignore')
                    break
        else:
            body_text = msg.get_payload(decode=True).decode(errors='ignore')

        snippet = body_text[:100]

        return {
            'id': message_id,
            'snippet': snippet,
            'body_text': body_text,
            'payload': {
                'headers': headers
            }
        }

    def mark_as_read(self, message_id: str):
        imap = self._get_imap()
        imap.store(message_id, '+FLAGS', '\\Seen')

    def move_to_trash(self, message_id: str):
        imap = self._get_imap()
        # Common trash folder names: Trash, Deleted Items
        imap.copy(message_id, 'Trash')
        imap.store(message_id, '+FLAGS', '\\Deleted')
        imap.expunge()

    def archive(self, message_id: str):
        imap = self._get_imap()
        imap.copy(message_id, 'Archive')
        imap.store(message_id, '+FLAGS', '\\Deleted')
        imap.expunge()

    def star(self, message_id: str):
        imap = self._get_imap()
        imap.store(message_id, '+FLAGS', '\\Flagged')

    def unstar(self, message_id: str):
        imap = self._get_imap()
        imap.store(message_id, '-FLAGS', '\\Flagged')

    def mark_important(self, message_id: str):
        # IMAP doesn't have a standard "Important" flag, but we can use a custom keyword
        imap = self._get_imap()
        imap.store(message_id, '+FLAGS', 'Important')

    def apply_labels(self, message_id: str, label_ids: Iterable[str]):
        imap = self._get_imap()
        for label in label_ids:
            # In IMAP, labels are often implemented as folders or keywords
            # For simplicity, we'll try to copy to a folder with that name
            try:
                imap.create(label)
            except:
                pass
            imap.copy(message_id, label)

    def forward_message(self, message_id: str, to: str):
        orig_msg_data = self.get_message(message_id)
        body = orig_msg_data.get('body_text', '')

        subject = "Fwd: "
        for h in orig_msg_data['payload']['headers']:
            if h['name'].lower() == 'subject':
                subject += h['value']
                break

        msg = MIMEText(f"Forwarded content:\n\n{body}")
        msg['Subject'] = subject
        msg['From'] = self.user
        msg['To'] = to

        with smtplib.SMTP_SSL(self.host.replace('imap', 'smtp')) as server:
            server.login(self.user, self.password)
            server.send_message(msg)

    def send_reply(self, message_id: str, subject: str, body: str):
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = self.user

        orig_msg_data = self.get_message(message_id)
        to = ""
        for h in orig_msg_data['payload']['headers']:
            if h['name'].lower() in ['reply-to', 'from']:
                to = h['value']
                break
        msg['To'] = to

        with smtplib.SMTP_SSL(self.host.replace('imap', 'smtp')) as server:
            server.login(self.user, self.password)
            server.send_message(msg)

class MockFossMailClient(FossMailClient):
    def __init__(self, host, port, user, password, ssl=True):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ssl = ssl
        self.email_address = user

    def _get_imap(self):
        return None

    def list_unread_messages(self):
        return [{'id': '1'}, {'id': '2'}]

    def get_message(self, message_id):
        return {
            'id': message_id,
            'snippet': 'Mock FOSS message',
            'body_text': 'This is a mock message from FossMailClient.',
            'payload': {'headers': [{'name': 'Subject', 'value': 'FOSS Mock'}, {'name': 'From', 'value': 'foss@example.com'}]}
        }

    def mark_as_read(self, message_id):
        logging.info(f"Mock FOSS: Marked {message_id} as read")

    def move_to_trash(self, message_id):
        logging.info(f"Mock FOSS: Moved {message_id} to trash")

    def archive(self, message_id):
        logging.info(f"Mock FOSS: Archived {message_id}")

    def star(self, message_id):
        logging.info(f"Mock FOSS: Starred {message_id}")

    def apply_labels(self, message_id, label_ids):
        logging.info(f"Mock FOSS: Applied labels {label_ids} to {message_id}")

    def forward_message(self, message_id, to):
        logging.info(f"Mock FOSS: Forwarded {message_id} to {to}")

    def send_reply(self, message_id, subject, body):
        logging.info(f"Mock FOSS: Replied to {message_id}")
