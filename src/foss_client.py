import imaplib
import smtplib
import email
from email.message import EmailMessage
import logging
import base64
from typing import List, Dict, Any, Optional, Iterable

class FossMailClient:
    def __init__(self, host: str, user: str, password: str, imap_port: int = 993, smtp_port: int = 587, use_ssl: bool = True):
        self.host = host
        self.user = user
        self.password = password
        self.imap_port = imap_port
        self.smtp_port = smtp_port
        self.use_ssl = use_ssl
        self.email_address = user
        logging.info(f"Initialized FossMailClient for {self.email_address}")

    def _get_imap_connection(self):
        if self.use_ssl:
            conn = imaplib.IMAP4_SSL(self.host, self.imap_port)
        else:
            conn = imaplib.IMAP4(self.host, self.imap_port)
        conn.login(self.user, self.password)
        return conn

    def _get_smtp_connection(self):
        conn = smtplib.SMTP(self.host, self.smtp_port)
        conn.starttls()
        conn.login(self.user, self.password)
        return conn

    @staticmethod
    def _get_body_text(payload: Any) -> str:
        """Compatibility helper for agent. Extract text from email message."""
        if isinstance(payload, email.message.Message):
            body = ""
            if payload.is_multipart():
                for part in payload.walk():
                    content_type = part.get_content_type()
                    content_disposition = str(part.get("Content-Disposition"))
                    if content_type == "text/plain" and "attachment" not in content_disposition:
                        payload_data = part.get_payload(decode=True)
                        if payload_data:
                            body += payload_data.decode('utf-8', errors='ignore')
            else:
                payload_data = payload.get_payload(decode=True)
                if payload_data:
                    body = payload_data.decode('utf-8', errors='ignore')
            return body.strip()
        return ""

    def list_unread_messages(self) -> List[Dict[str, str]]:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            status, response = conn.search(None, 'UNSEEN')
            if status != 'OK':
                return []
            msg_ids = response[0].split()
            return [{'id': mid.decode()} for mid in msg_ids]
        finally:
            conn.logout()

    def get_message(self, message_id: str) -> Dict[str, Any]:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            status, response = conn.fetch(message_id, '(RFC822)')
            if status != 'OK':
                return {}
            raw_email = response[0][1]
            msg = email.message_from_bytes(raw_email)

            # Convert to Gmail-like structure for the agent
            headers = []
            for k, v in msg.items():
                headers.append({'name': k, 'value': v})

            return {
                'id': message_id,
                'snippet': msg.get('Subject', '')[:100],
                'payload': {
                    'headers': headers,
                    'body_object': msg # Pass the msg object for _get_body_text
                }
            }
        finally:
            conn.logout()

    def mark_as_read(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Seen')
        finally:
            conn.logout()

    def move_to_trash(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            # Try to move to Trash folder
            status, _ = conn.copy(message_id, "Trash")
            if status == 'OK':
                conn.store(message_id, '+FLAGS', '\\Deleted')
                conn.expunge()
            else:
                # Fallback: just mark deleted
                conn.store(message_id, '+FLAGS', '\\Deleted')
                conn.expunge()
        finally:
            conn.logout()

    def archive(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            status, _ = conn.copy(message_id, "Archive")
            if status == 'OK':
                conn.store(message_id, '+FLAGS', '\\Deleted')
                conn.expunge()
        finally:
            conn.logout()

    def star(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Flagged')
        finally:
            conn.logout()

    def unstar(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            conn.store(message_id, '-FLAGS', '\\Flagged')
        finally:
            conn.logout()

    def mark_important(self, message_id: str) -> None:
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', 'IMPORTANT')
        finally:
            conn.logout()

    def forward_message(self, message_id: str, to: str) -> None:
        msg_data = self.get_message(message_id)
        msg_obj = msg_data['payload']['body_object']

        fwd = EmailMessage()
        fwd.set_content(f"Forwarded content:\n\n{self._get_body_text(msg_obj)}")
        fwd['To'] = to
        fwd['From'] = self.email_address
        fwd['Subject'] = f"Fwd: {msg_obj.get('Subject', '(no subject)')}"

        conn = self._get_smtp_connection()
        try:
            conn.send_message(fwd)
        finally:
            conn.quit()

    def send_reply(self, message_id: str, subject: str, body: str) -> None:
        msg_data = self.get_message(message_id)
        msg_obj = msg_data['payload']['body_object']

        reply = EmailMessage()
        reply.set_content(body)
        reply['To'] = msg_obj.get('From')
        reply['From'] = self.email_address
        reply['Subject'] = subject
        reply['In-Reply-To'] = msg_obj.get('Message-ID')

        conn = self._get_smtp_connection()
        try:
            conn.send_message(reply)
        finally:
            conn.quit()

    def apply_labels(self, message_id: str, labels: Iterable[str]) -> None:
        # IMAP doesn't have "labels" in the same way, but we can use keywords or folders
        conn = self._get_imap_connection()
        try:
            conn.select("INBOX")
            for label in labels:
                # Use keywords for labels
                conn.store(message_id, '+FLAGS', label)
        finally:
            conn.logout()
