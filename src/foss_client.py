import imaplib
import smtplib
import email
from email.mime.text import MIMEText
import logging
from typing import List, Dict, Any, Optional, Iterable

class FossMailClient:
    """
    A 100% FOSS Mail Client using standard IMAP and SMTP protocols.
    Supports non-proprietary mail providers.
    """
    def __init__(self, email_address, password, imap_server, smtp_server, imap_port=993, smtp_port=587):
        self.email_address = email_address
        self.password = password
        self.imap_server = imap_server
        self.smtp_server = smtp_server
        self.imap_port = imap_port
        self.smtp_port = smtp_port
        logging.info(f"Initialized FossMailClient for {self.email_address}")

    def list_unread_messages(self) -> List[Dict[str, str]]:
        """List unread messages using IMAP."""
        messages = []
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            status, response = mail.search(None, 'UNSEEN')
            if status == 'OK':
                for num in response[0].split():
                    messages.append({'id': num.decode()})
            mail.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Error for {self.email_address}: {e}")
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        """Fetch a specific message using IMAP."""
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            status, response = mail.fetch(message_id, '(RFC822)')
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
                    if part.get_content_type() == "text/plain":
                        body_text += part.get_payload(decode=True).decode(errors='ignore')
            else:
                body_text = msg.get_payload(decode=True).decode(errors='ignore')

            mail.logout()
            return {
                'id': message_id,
                'snippet': body_text[:100],
                'payload': {
                    'headers': headers,
                    'parts': []
                },
                'body_text': body_text
            }
        except Exception as e:
            logging.error(f"FOSS IMAP Fetch Error for {message_id}: {e}")
            return {}

    def mark_as_read(self, message_id: str) -> None:
        """Mark message as read (SEEN) in IMAP."""
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            mail.store(message_id, '+FLAGS', '\\Seen')
            mail.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Mark Read Error: {e}")

    def move_to_trash(self, message_id: str) -> None:
        """Move message to Trash folder in IMAP."""
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            mail.copy(message_id, "Trash")
            mail.store(message_id, '+FLAGS', '\\Deleted')
            mail.expunge()
            mail.logout()
        except Exception as e:
            logging.error(f"FOSS IMAP Trash Error: {e}")

    def send_reply(self, original_message_id: str, subject: str, body: str) -> None:
        """Send a reply using SMTP."""
        try:
            msg = MIMEText(body)
            msg['Subject'] = subject
            msg['From'] = self.email_address

            orig_msg = self.get_message(original_message_id)
            to = next((h['value'] for h in orig_msg.get('payload', {}).get('headers', []) if h['name'].lower() == 'from'), None)
            if not to:
                return
            msg['To'] = to

            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                server.send_message(msg)
            logging.info(f"FOSS SMTP: Reply sent to {to}")
        except Exception as e:
            logging.error(f"FOSS SMTP Error: {e}")

    def apply_labels(self, message_id: str, label_ids: Iterable[str]) -> None:
        """Simulate labels using IMAP folders."""
        for label in label_ids:
            try:
                mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
                mail.login(self.email_address, self.password)
                mail.create(label)
                mail.copy(message_id, label)
                mail.logout()
            except Exception:
                pass

    def archive(self, msg_id):
        self.apply_labels(msg_id, ["Archive"])
        logging.info(f"FOSS IMAP: Archived {msg_id}")

    def star(self, msg_id):
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            mail.store(msg_id, '+FLAGS', '\\Flagged')
            mail.logout()
            logging.info(f"FOSS IMAP: Starred (Flagged) {msg_id}")
        except Exception as e:
            logging.error(f"FOSS IMAP Star Error: {e}")

    def unstar(self, msg_id):
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            mail.store(msg_id, '-FLAGS', '\\Flagged')
            mail.logout()
            logging.info(f"FOSS IMAP: Unstarred (Unflagged) {msg_id}")
        except Exception as e:
            logging.error(f"FOSS IMAP Unstar Error: {e}")

    def mark_important(self, msg_id):
        # IMAP doesn't have a standard 'Important' flag like Gmail, use a custom keyword or just log
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.email_address, self.password)
            mail.select("inbox")
            mail.store(msg_id, '+FLAGS', 'Important')
            mail.logout()
            logging.info(f"FOSS IMAP: Marked Important (Keyword) {msg_id}")
        except Exception as e:
            logging.error(f"FOSS IMAP Mark Important Error: {e}")

    def forward_message(self, msg_id, to):
        try:
            orig = self.get_message(msg_id)
            msg = MIMEText(orig.get('body_text', ''))
            msg['Subject'] = "Fwd: " + next((h['value'] for h in orig.get('payload', {}).get('headers', []) if h['name'].lower() == 'subject'), '(no subject)')
            msg['From'] = self.email_address
            msg['To'] = to
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                server.send_message(msg)
            logging.info(f"FOSS SMTP: Forwarded {msg_id} to {to}")
        except Exception as e:
            logging.error(f"FOSS Forward Error: {e}")

    @staticmethod
    def _get_body_text(payload):
        # Handle cases where payload might be from Gmail or FOSS client
        if 'body_text' in payload:
            return payload['body_text']
        return ""
