import imaplib
import smtplib
import email
from email.mime.text import MIMEText
from email.utils import parseaddr
import logging
import threading
import time
from typing import List, Dict, Any, Optional, Iterable

__all__ = ['FossMailClient']

class FossMailClient:
    """
    A 100% FOSS alternative mail client using standard IMAP and SMTP protocols.
    Supports non-proprietary mail providers.
    """
    def __init__(self, imap_server: str, smtp_server: str, email_address: str, password: str, imap_port: int = 993, smtp_port: int = 587):
        self.imap_server = imap_server
        self.smtp_server = smtp_server
        self.email_address = email_address
        self.password = password
        self.imap_port = imap_port
        self.smtp_port = smtp_port
        self._lock = threading.Lock()

    def _get_imap_connection(self):
        conn = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
        conn.login(self.email_address, self.password)
        return conn

    def list_unread_messages(self) -> List[Dict[str, str]]:
        """List all unread messages from INBOX."""
        messages = []
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                status, response = conn.search(None, 'UNSEEN')
                if status == 'OK':
                    for msg_num in response[0].split():
                        messages.append({'id': msg_num.decode()})
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client IMAP error: {e}")
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        """Fetch a specific message by its IMAP ID."""
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                status, response = conn.fetch(message_id, '(RFC822)')
                if status != 'OK':
                    conn.logout()
                    return {}

                raw_email = response[0][1]
                msg = email.message_from_bytes(raw_email)

                # Convert email.message.Message to a structure compatible with GmailClient's format
                headers = []
                for k, v in msg.items():
                    headers.append({'name': k, 'value': v})

                body_text = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        if part.get_content_type() == "text/plain":
                            body_text += part.get_payload(decode=True).decode('utf-8', errors='ignore')
                else:
                    body_text = msg.get_payload(decode=True).decode('utf-8', errors='ignore')

                result = {
                    'id': message_id,
                    'snippet': body_text[:100],
                    'payload': {
                        'headers': headers,
                        'parts': [] # Simplified
                    },
                    'body_text': body_text
                }
                conn.logout()
                return result
            except Exception as e:
                logging.error(f"FOSS Client error fetching message {message_id}: {e}")
                return {}

    def mark_as_read(self, message_id: str):
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                conn.store(message_id, '+FLAGS', '\\Seen')
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error marking read {message_id}: {e}")

    def move_to_trash(self, message_id: str):
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                # Try to move to Trash or Deleted Items, fallback to delete
                res, data = conn.copy(message_id, 'Trash')
                if res == 'OK':
                    conn.store(message_id, '+FLAGS', '\\Deleted')
                else:
                    conn.store(message_id, '+FLAGS', '\\Deleted')
                conn.expunge()
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error trashing {message_id}: {e}")

    def apply_labels(self, message_id: str, labels: Iterable[str]):
        """For IMAP, we map labels to IMAP folders by copying."""
        with self._lock:
            try:
                conn = self._get_imap_connection()
                for label in labels:
                    conn.copy(message_id, label)
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error applying labels to {message_id}: {e}")

    def archive(self, message_id: str):
        self.apply_labels(message_id, ['Archive'])
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                conn.store(message_id, '+FLAGS', '\\Deleted')
                conn.expunge()
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error archiving {message_id}: {e}")

    def star(self, message_id: str):
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                conn.store(message_id, '+FLAGS', '\\Flagged')
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error starring {message_id}: {e}")

    def unstar(self, message_id: str):
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                conn.store(message_id, '-FLAGS', '\\Flagged')
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error unstarring {message_id}: {e}")

    def mark_important(self, message_id: str):
        # IMAP doesn't have a direct 'Important' flag, using a custom keyword
        with self._lock:
            try:
                conn = self._get_imap_connection()
                conn.select('INBOX')
                conn.store(message_id, '+FLAGS', 'Important')
                conn.logout()
            except Exception as e:
                logging.error(f"FOSS Client error marking important {message_id}: {e}")

    def send_reply(self, original_message_id: str, subject: str, body: str):
        """Send a reply via SMTP."""
        orig_msg = self.get_message(original_message_id)
        headers = {h['name'].lower(): h['value'] for h in orig_msg.get('payload', {}).get('headers', [])}
        to_email = headers.get('reply-to', headers.get('from'))

        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = self.email_address
        msg['To'] = to_email
        if 'message-id' in headers:
            msg['In-Reply-To'] = headers['message-id']
            msg['References'] = headers['message-id']

        try:
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                server.send_message(msg)
        except Exception as e:
            logging.error(f"FOSS Client error sending reply: {e}")

    def forward_message(self, message_id: str, to: str):
        orig_msg = self.get_message(message_id)
        body = orig_msg.get('body_text', '')

        msg = MIMEText(f"Forwarded content:\n\n{body}")
        msg['Subject'] = f"Fwd: {next((h['value'] for h in orig_msg['payload']['headers'] if h['name'].lower() == 'subject'), '(no subject)')}"
        msg['From'] = self.email_address
        msg['To'] = to

        try:
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                server.send_message(msg)
        except Exception as e:
            logging.error(f"FOSS Client error forwarding: {e}")

    @property
    def service(self):
        # For compatibility with MailAgent checks if needed
        return self
