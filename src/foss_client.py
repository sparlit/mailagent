import imaplib
import smtplib
import email
from email.mime.text import MIMEText
import logging
import re
from typing import List, Dict, Any, Optional

class FossMailClient:
    """
    A 100% FOSS mail client using standard IMAP and SMTP protocols.
    Supports non-proprietary mail providers.
    """
    def __init__(self, config_data: Dict[str, Any]):
        self.email_address = config_data.get('email')
        self.password = config_data.get('password')
        self.imap_server = config_data.get('imap_server')
        self.imap_port = config_data.get('imap_port', 993)
        self.smtp_server = config_data.get('smtp_server')
        self.smtp_port = config_data.get('smtp_port', 587)
        logging.info(f"Initialized FossMailClient for {self.email_address}")

    def _get_imap_conn(self):
        conn = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
        conn.login(self.email_address, self.password)
        return conn

    def list_unread_messages(self) -> List[Dict[str, str]]:
        messages = []
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            status, data = conn.search(None, 'UNSEEN')
            if status == 'OK':
                for num in data[0].split():
                    messages.append({'id': num.decode()})
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP error: {e}")
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            status, data = conn.fetch(message_id, '(RFC822)')
            if status != 'OK':
                return {}

            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)

            headers = []
            for name, value in msg.items():
                headers.append({'name': name, 'value': value})

            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        body = part.get_payload(decode=True).decode(errors='ignore')
                        break
            else:
                body = msg.get_payload(decode=True).decode(errors='ignore')

            conn.logout()
            return {
                'id': message_id,
                'snippet': body[:100],
                'payload': {
                    'headers': headers,
                    'parts': [] # Simplified
                },
                'body_text': body
            }
        except Exception as e:
            logging.error(f"FOSS Fetch error: {e}")
            return {}

    def mark_as_read(self, message_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Seen')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Mark Read error: {e}")

    def move_to_trash(self, message_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Deleted')
            conn.expunge()
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Trash error: {e}")

    def apply_labels(self, message_id: str, labels: List[str]):
        # IMAP keywords/flags vary by server, but we can try to use them as flags
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            for label in labels:
                conn.store(message_id, '+FLAGS', label)
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Apply Labels error: {e}")

    def send_reply(self, original_message_id: str, subject: str, body: str):
        # Implement reply via SMTP
        try:
            orig = self.get_message(original_message_id)
            headers = {h['name'].lower(): h['value'] for h in orig.get('payload', {}).get('headers', [])}
            to = headers.get('reply-to', headers.get('from'))

            msg = MIMEText(body)
            msg['Subject'] = subject
            msg['From'] = self.email_address
            msg['To'] = to
            msg['In-Reply-To'] = headers.get('message-id')

            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                server.send_message(msg)
            logging.info(f"FOSS Reply sent to {to}")
        except Exception as e:
            logging.error(f"FOSS SMTP error: {e}")

    def archive(self, message_id: str):
        # Archive often means moving to an 'Archive' folder
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.copy(message_id, "Archive")
            conn.store(message_id, '+FLAGS', '\\Deleted')
            conn.expunge()
            conn.logout()
        except Exception as e:
            logging.info("Archive folder might not exist, skipping FOSS archive")

    def star(self, message_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Star error: {e}")

    def unstar(self, message_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '-FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Unstar error: {e}")

    def mark_important(self, message_id: str):
        # FOSS standard doesn't have a direct equivalent to Gmail's IMPORTANT, use a flag
        return self.apply_labels(message_id, ["$Important"])

    @staticmethod
    def _get_body_text(payload: Dict[str, Any]) -> str:
        # Compatibility helper
        return payload.get('body_text', '')
