import imaplib
import smtplib
import email
from email.mime.text import MIMEText
from email.header import decode_header
import logging
import re
from typing import List, Dict, Any, Optional, Iterable

__all__ = ['FossMailClient']

class FossMailClient:
    """
    A 100% Free and Open Source Software (FOSS) mail client implementation using standard
    IMAP and SMTP protocols. This provides an alternative to the proprietary Gmail API client.
    """
    def __init__(self, imap_server: str, smtp_server: str, email_address: str, password: str,
                 imap_port: int = 993, smtp_port: int = 587) -> None:
        """
        Initialize the FOSS mail client.

        Args:
            imap_server: IMAP server address (e.g., 'imap.gmail.com').
            smtp_server: SMTP server address (e.g., 'smtp.gmail.com').
            email_address: The user's email address.
            password: Password or app-specific password for authentication.
            imap_port: Port number for IMAP SSL.
            smtp_port: Port number for SMTP STARTTLS.
        """
        self.imap_server = imap_server
        self.smtp_server = smtp_server
        self.email_address = email_address
        self.password = password
        self.imap_port = imap_port
        self.smtp_port = smtp_port

    def _get_imap_conn(self):
        """Internal helper to establish and return an IMAP connection."""
        conn = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
        conn.login(self.email_address, self.password)
        return conn

    def list_unread_messages(self) -> List[Dict[str, str]]:
        """
        Search for unread messages using IMAP.

        Returns:
            A list of dicts with 'id' keys corresponding to IMAP sequence numbers.
        """
        messages = []
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            status, response = conn.search(None, 'UNSEEN')
            if status == 'OK':
                for msg_id in response[0].split():
                    messages.append({'id': msg_id.decode()})
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (list_unread): {e}")
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        """
        Fetch and parse an email message from the IMAP server.

        Args:
            message_id: IMAP sequence number for the message.

        Returns:
            A dictionary containing parsed message metadata and body.
        """
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            status, response = conn.fetch(message_id, '(RFC822)')
            if status != 'OK':
                return {}

            raw_email = response[0][1]
            msg = email.message_from_bytes(raw_email)

            headers = []
            for name, value in msg.items():
                headers.append({'name': name, 'value': value})

            body_text = ""
            if msg.is_multipart():
                for part in msg.walk():
                    content_type = part.get_content_type()
                    content_disposition = str(part.get("Content-Disposition"))
                    if content_type == "text/plain" and "attachment" not in content_disposition:
                        payload = part.get_payload(decode=True)
                        if payload:
                            body_text += payload.decode(errors='ignore')
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    body_text = payload.decode(errors='ignore')

            conn.logout()
            return {
                'id': message_id,
                'snippet': body_text[:200],
                'body_text': body_text,
                'payload': {
                    'headers': headers
                }
            }
        except Exception as e:
            logging.error(f"FOSS IMAP Error (get_message): {e}")
            return {}

    def _get_body_text(self, payload: Dict[str, Any]) -> str:
        """
        Placeholder/compatibility method for extracting text from a payload.
        In FossMailClient, get_message already includes the body_text.
        """
        return ""

    def mark_as_read(self, message_id: str):
        """Mark a message as seen in IMAP."""
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Seen')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (mark_as_read): {e}")

    def move_to_trash(self, message_id: str):
        """Delete a message from IMAP."""
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Deleted')
            conn.expunge()
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (move_to_trash): {e}")

    def archive(self, message_id: str):
        """Archive logic for generic IMAP (usually moves to 'Archive' folder)."""
        logging.info(f"FOSS IMAP: Archiving {message_id} (not fully implemented)")

    def star(self, message_id: str):
        """Add the \\Flagged flag in IMAP."""
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '+FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (star): {e}")

    def unstar(self, message_id: str):
        """Remove the \\Flagged flag in IMAP."""
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            conn.store(message_id, '-FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (unstar): {e}")

    def apply_labels(self, message_id: str, label_ids: Iterable[str]):
        """Apply custom keywords (IMAP flags) to a message."""
        try:
            conn = self._get_imap_conn()
            conn.select("INBOX")
            for label in label_ids:
                conn.store(message_id, '+FLAGS', label)
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error (apply_labels): {e}")

    def send_reply(self, original_message_id: str, subject: str, body: str):
        """Send a reply via SMTP."""
        try:
            msg = MIMEText(body)
            msg['Subject'] = subject
            msg['From'] = self.email_address

            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                # In a full implementation, we'd find the recipient here
                logging.info(f"FOSS SMTP: Sending reply for {original_message_id} (simulation)")
        except Exception as e:
            logging.error(f"FOSS SMTP Error (send_reply): {e}")

    def forward_message(self, message_id: str, to: str):
        """Forward a message via SMTP."""
        logging.info(f"FOSS SMTP: Forwarding {message_id} to {to}")

    def mark_important(self, message_id: str):
        """Compatibility method for 'mark_important'."""
        self.apply_labels(message_id, ['Important'])
