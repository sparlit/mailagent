import imaplib
import smtplib
import email
import logging
import re
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Any, Optional, Iterable

class FossMailClient:
    """
    A 100% FOSS Mail Client using IMAP and SMTP.
    """
    def __init__(self, config_dict: Dict[str, Any]):
        self.email_address = config_dict.get('email')
        self.password = config_dict.get('password')
        self.imap_server = config_dict.get('imap_server')
        self.imap_port = config_dict.get('imap_port', 993)
        self.smtp_server = config_dict.get('smtp_server')
        self.smtp_port = config_dict.get('smtp_port', 587)
        self._labels_cache = {}

    def _get_imap_conn(self):
        conn = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
        conn.login(self.email_address, self.password)
        return conn

    def list_unread_messages(self) -> List[Dict[str, str]]:
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            status, response = conn.search(None, 'UNSEEN')
            if status != 'OK':
                return []

            msg_ids = response[0].split()
            return [{'id': mid.decode()} for mid in msg_ids]
        finally:
            conn.logout()

    def get_message(self, message_id: str) -> Dict[str, Any]:
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            status, response = conn.fetch(message_id, '(RFC822)')
            if status != 'OK':
                raise Exception(f"Failed to fetch message {message_id}")

            raw_email = response[0][1]
            msg = email.message_from_bytes(raw_email)

            headers = []
            for name, value in msg.items():
                headers.append({'name': name, 'value': value})

            payload = {'headers': headers}

            # Simple body extraction
            body_text = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == 'text/plain':
                        body_text += part.get_payload(decode=True).decode(errors='ignore')
            else:
                body_text = msg.get_payload(decode=True).decode(errors='ignore')

            return {
                'id': message_id,
                'snippet': body_text[:100],
                'body_text': body_text,
                'payload': payload
            }
        finally:
            conn.logout()

    def mark_as_read(self, message_id: str):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            conn.store(message_id, '+FLAGS', '\\Seen')
        finally:
            conn.logout()

    def move_to_trash(self, message_id: str):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            # Try to find Trash folder
            status, folders = conn.list()
            trash_folder = 'Trash'
            for f in folders:
                if b'Trash' in f or b'Bin' in f:
                    trash_folder = f.decode().split(' "/" ')[-1].strip('"')
                    break

            conn.copy(message_id, trash_folder)
            conn.store(message_id, '+FLAGS', '\\Deleted')
            conn.expunge()
        finally:
            conn.logout()

    def archive(self, message_id: str):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            conn.copy(message_id, 'Archive')
            conn.store(message_id, '+FLAGS', '\\Deleted')
            conn.expunge()
        except Exception as e:
            logging.error(f"Foss archive failed (ensure 'Archive' folder exists): {e}")
        finally:
            conn.logout()

    def star(self, message_id: str):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            conn.store(message_id, '+FLAGS', '\\Flagged')
        finally:
            conn.logout()

    def unstar(self, message_id: str):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            conn.store(message_id, '-FLAGS', '\\Flagged')
        finally:
            conn.logout()

    def mark_important(self, message_id: str):
        # IMAP doesn't have a standard 'Important' flag like Gmail,
        # but we can use a custom keyword if the server supports it.
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            conn.store(message_id, '+FLAGS', 'Important')
        finally:
            conn.logout()

    def apply_labels(self, message_id: str, labels: Iterable[str]):
        conn = self._get_imap_conn()
        try:
            conn.select('INBOX')
            for label in labels:
                # Use IMAP Keywords for labels
                conn.store(message_id, '+FLAGS', label)
        finally:
            conn.logout()

    def send_reply(self, message_id: str, subject: str, body: str):
        orig_msg = self.get_message(message_id)
        headers = {h['name'].lower(): h['value'] for h in orig_msg.get('payload', {}).get('headers', [])}
        to = headers.get('reply-to', headers.get('from'))

        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['To'] = to
        msg['From'] = self.email_address
        msg['In-Reply-To'] = headers.get('message-id')
        msg['References'] = headers.get('message-id')

        with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
            server.starttls()
            server.login(self.email_address, self.password)
            server.send_message(msg)

    def forward_message(self, message_id: str, to: str):
        orig_msg = self.get_message(message_id)

        msg = MIMEMultipart()
        msg['Subject'] = f"Fwd: {orig_msg.get('snippet', '')}" # Simplified
        msg['To'] = to
        msg['From'] = self.email_address

        body = MIMEText(f"Forwarded content:\n\n{orig_msg.get('body_text', '')}")
        msg.attach(body)

        with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
            server.starttls()
            server.login(self.email_address, self.password)
            server.send_message(msg)

class MockFossMailClient(FossMailClient):
    def __init__(self, config_dict):
        self.email_address = config_dict.get('email', 'mock@foss.com')
        logging.info(f"Initialized MockFossMailClient for {self.email_address}")

    def list_unread_messages(self):
        return [{'id': f'mock_foss_{i}'} for i in range(1, 3)]

    def get_message(self, message_id):
        return {
            'id': message_id,
            'snippet': 'Mock FOSS message',
            'body_text': 'Mock FOSS body',
            'payload': {'headers': [{'name': 'Subject', 'value': 'FOSS Rocks'}, {'name': 'From', 'value': 'foss@example.com'}]}
        }

    def mark_as_read(self, message_id): logging.info(f"MockFoss: Read {message_id}")
    def move_to_trash(self, message_id): logging.info(f"MockFoss: Trash {message_id}")
    def archive(self, message_id): logging.info(f"MockFoss: Archive {message_id}")
    def star(self, message_id): logging.info(f"MockFoss: Star {message_id}")
    def unstar(self, message_id): logging.info(f"MockFoss: Unstar {message_id}")
    def mark_important(self, message_id): logging.info(f"MockFoss: Important {message_id}")
    def apply_labels(self, message_id, labels): logging.info(f"MockFoss: Labels {labels} for {message_id}")
    def send_reply(self, message_id, subject, body): logging.info(f"MockFoss: Reply to {message_id}")
    def forward_message(self, message_id, to): logging.info(f"MockFoss: Forward {message_id} to {to}")
