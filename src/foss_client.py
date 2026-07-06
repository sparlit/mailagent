import imaplib
import smtplib
import email
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import logging
import re
from typing import List, Dict, Any, Optional

class FossMailClient:
    def __init__(self, imap_server, imap_user, imap_password, smtp_server, smtp_port=587, use_ssl=True):
        self.imap_server = imap_server
        self.imap_user = imap_user
        self.imap_password = imap_password
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.use_ssl = use_ssl
        self.email_address = imap_user

    def _get_imap_conn(self):
        if self.use_ssl:
            conn = imaplib.IMAP4_SSL(self.imap_server)
        else:
            conn = imaplib.IMAP4(self.imap_server)
        conn.login(self.imap_user, self.imap_password)
        return conn

    def list_unread_messages(self) -> List[Dict[str, Any]]:
        messages = []
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            status, response = conn.search(None, 'UNSEEN')
            if status == 'OK':
                for num in response[0].split():
                    messages.append({'id': num.decode()})
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error listing unread: {e}")
        return messages

    def get_message(self, msg_id: str) -> Dict[str, Any]:
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            status, response = conn.fetch(msg_id, '(RFC822)')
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
                    if part.get_content_type() == "text/plain":
                        body_text = part.get_payload(decode=True).decode(errors='ignore')
                        break
            else:
                body_text = msg.get_payload(decode=True).decode(errors='ignore')

            snippet = body_text[:100] if body_text else ""

            conn.logout()
            return {
                'id': msg_id,
                'snippet': snippet,
                'body_text': body_text,
                'payload': {
                    'headers': headers
                }
            }
        except Exception as e:
            logging.error(f"FOSS Client error getting message {msg_id}: {e}")
            return {}

    def mark_as_read(self, msg_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            conn.store(msg_id, '+FLAGS', '\\Seen')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error marking as read {msg_id}: {e}")

    def move_to_trash(self, msg_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            # Attempt to move to Trash folder, or just delete if not found
            # This is server dependent, common names: Trash, Deleted, Deleted Items
            status, _ = conn.copy(msg_id, 'Trash')
            if status == 'OK':
                conn.store(msg_id, '+FLAGS', '\\Deleted')
                conn.expunge()
            else:
                # Fallback to just marking deleted
                conn.store(msg_id, '+FLAGS', '\\Deleted')
                conn.expunge()
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error moving to trash {msg_id}: {e}")

    def apply_labels(self, msg_id: str, labels: List[str]):
        # IMAP uses keywords/flags instead of arbitrary labels usually
        # But we can try to copy to a folder named as the label
        try:
            conn = self._get_imap_conn()
            for label in labels:
                conn.create(label) # Ensure folder exists
                conn.copy(msg_id, label)
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error applying labels {msg_id}: {e}")

    def archive(self, msg_id: str):
        # Archive usually means moving out of INBOX
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            conn.create('Archive')
            conn.copy(msg_id, 'Archive')
            conn.store(msg_id, '+FLAGS', '\\Deleted')
            conn.expunge()
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error archiving {msg_id}: {e}")

    def star(self, msg_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            conn.store(msg_id, '+FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error starring {msg_id}: {e}")

    def unstar(self, msg_id: str):
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            conn.store(msg_id, '-FLAGS', '\\Flagged')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error unstarring {msg_id}: {e}")

    def mark_important(self, msg_id: str):
        # Some IMAP servers support $Urgent or custom flags
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            conn.store(msg_id, '+FLAGS', '$Urgent')
            conn.logout()
        except Exception as e:
            logging.error(f"FOSS Client error marking important {msg_id}: {e}")

    def send_reply(self, msg_id: str, subject: str, body: str):
        try:
            # Need to get original message to find 'To' and 'Message-ID'
            orig_msg_data = self.get_message(msg_id)
            orig_headers = {h['name'].lower(): h['value'] for h in orig_msg_data.get('payload', {}).get('headers', [])}

            to_email = orig_headers.get('reply-to') or orig_headers.get('from')
            if not to_email:
                logging.error(f"Could not find recipient for reply to {msg_id}")
                return

            msg = MIMEMultipart()
            msg['From'] = self.imap_user
            msg['To'] = to_email
            msg['Subject'] = subject
            msg['In-Reply-To'] = orig_headers.get('message-id', '')
            msg['References'] = orig_headers.get('message-id', '')

            msg.attach(MIMEText(body, 'plain'))

            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.imap_user, self.imap_password)
                server.send_message(msg)

            logging.info(f"FOSS Client sent reply to {to_email}")
        except Exception as e:
            logging.error(f"FOSS Client error sending reply to {msg_id}: {e}")

    def forward_message(self, msg_id: str, to_email: str):
        try:
            conn = self._get_imap_conn()
            conn.select('INBOX')
            status, response = conn.fetch(msg_id, '(RFC822)')
            raw_email = response[0][1]
            orig_msg = email.message_from_bytes(raw_email)

            msg = MIMEMultipart()
            msg['From'] = self.imap_user
            msg['To'] = to_email
            msg['Subject'] = "Fwd: " + orig_msg.get('Subject', '')

            msg.attach(MIMEText("---------- Forwarded message ----------\n", 'plain'))
            # Simplify: just attach original as text if possible
            if orig_msg.is_multipart():
                for part in orig_msg.walk():
                    if part.get_content_type() == "text/plain":
                        msg.attach(MIMEText(part.get_payload(decode=True).decode(errors='ignore'), 'plain'))
                        break
            else:
                 msg.attach(MIMEText(orig_msg.get_payload(decode=True).decode(errors='ignore'), 'plain'))

            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.imap_user, self.imap_password)
                server.send_message(msg)

            conn.logout()
            logging.info(f"FOSS Client forwarded message {msg_id} to {to_email}")
        except Exception as e:
            logging.error(f"FOSS Client error forwarding {msg_id}: {e}")

class MockFossMailClient(FossMailClient):
    def __init__(self, *args, **kwargs):
        self.email_address = kwargs.get('imap_user', 'mock@foss.com')
    def list_unread_messages(self): return []
    def get_message(self, msg_id): return {}
    def mark_as_read(self, msg_id): pass
    def move_to_trash(self, msg_id): pass
    def apply_labels(self, msg_id, labels): pass
    def archive(self, msg_id): pass
    def star(self, msg_id): pass
    def unstar(self, msg_id): pass
    def mark_important(self, msg_id): pass
    def send_reply(self, msg_id, subject, body): pass
    def forward_message(self, msg_id, to_email): pass
