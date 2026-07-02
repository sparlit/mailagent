import imaplib
import smtplib
import email
from email.mime.text import MIMEText
from email.header import decode_header
import logging
import threading
import time
import socket
import re
from typing import List, Dict, Any, Optional, Iterable

__all__ = ['FossMailClient']

class FossMailClient:
    def __init__(self, host: str, user: str, password: str, imap_port: int = 993, smtp_port: int = 587, use_ssl: bool = True):
        self.host = host
        self.user = user
        self.password = password
        self.imap_port = imap_port
        self.smtp_port = smtp_port
        self.use_ssl = use_ssl
        self.email_address = user
        self._lock = threading.Lock()
        logging.info(f"Initialized FossMailClient for {self.user} at {self.host}")

    def _get_imap(self):
        if self.use_ssl:
            client = imaplib.IMAP4_SSL(self.host, self.imap_port)
        else:
            client = imaplib.IMAP4(self.host, self.imap_port)
        client.login(self.user, self.password)
        return client

    def _get_smtp(self):
        client = smtplib.SMTP(self.host, self.smtp_port)
        client.starttls()
        client.login(self.user, self.password)
        return client

    def list_unread_messages(self) -> List[Dict[str, str]]:
        messages = []
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                status, response = imap.search(None, "UNSEEN")
                if status == 'OK':
                    for msg_id in response[0].split():
                        messages.append({'id': msg_id.decode()})
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error listing unread messages: {e}")
        return messages

    def get_message(self, message_id: str) -> Dict[str, Any]:
        result = {'id': message_id, 'payload': {'headers': []}, 'snippet': '', 'body_text': ''}
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                status, response = imap.fetch(message_id, "(RFC822)")
                if status == 'OK':
                    raw_email = response[0][1]
                    msg = email.message_from_bytes(raw_email)

                    # Extract headers
                    for header, value in msg.items():
                        result['payload']['headers'].append({'name': header, 'value': value})

                    # Extract snippet and body
                    body = ""
                    if msg.is_multipart():
                        for part in msg.walk():
                            content_type = part.get_content_type()
                            if content_type == "text/plain":
                                body += part.get_payload(decode=True).decode(errors='ignore')
                    else:
                        body = msg.get_payload(decode=True).decode(errors='ignore')

                    result['body_text'] = body
                    result['snippet'] = body[:100] + "..." if len(body) > 100 else body
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error getting message {message_id}: {e}")
        return result

    def mark_as_read(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                imap.store(message_id, '+FLAGS', '\\Seen')
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error marking as read {message_id}: {e}")

    def move_to_trash(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                # Try to find Trash folder
                status, folders = imap.list()
                trash_folder = "Trash"
                for folder in folders:
                    if b"Trash" in folder or b"Deleted" in folder:
                        trash_folder = folder.split(b' "/" ')[-1].decode().strip('"')
                        break

                imap.copy(message_id, trash_folder)
                imap.store(message_id, '+FLAGS', '\\Deleted')
                imap.expunge()
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error moving to trash {message_id}: {e}")

    def archive(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                imap.copy(message_id, "Archive")
                imap.store(message_id, '+FLAGS', '\\Deleted')
                imap.expunge()
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error archiving {message_id}: {e}")

    def star(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                imap.store(message_id, '+FLAGS', '\\Starred')
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error starring {message_id}: {e}")

    def unstar(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                imap.store(message_id, '-FLAGS', '\\Starred')
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error unstarring {message_id}: {e}")

    def mark_important(self, message_id: str):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                imap.store(message_id, '+FLAGS', 'IMPORTANT')
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error marking important {message_id}: {e}")

    def forward_message(self, message_id: str, to: str):
        msg_data = self.get_message(message_id)
        subject = "Fwd: " + next((h['value'] for h in msg_data['payload']['headers'] if h['name'].lower() == 'subject'), '(no subject)')
        body = msg_data['body_text']

        forward_msg = MIMEText(f"Forwarded message:\n\n{body}")
        forward_msg['Subject'] = subject
        forward_msg['From'] = self.user
        forward_msg['To'] = to

        with self._lock:
            try:
                smtp = self._get_smtp()
                smtp.send_message(forward_msg)
                smtp.quit()
            except Exception as e:
                logging.error(f"FOSS: Error forwarding message {message_id}: {e}")

    def send_reply(self, message_id: str, subject: str, body: str):
        msg_data = self.get_message(message_id)
        to = next((h['value'] for h in msg_data['payload']['headers'] if h['name'].lower() == 'from'), None)

        if not to:
            logging.error(f"FOSS: Could not find recipient for reply to {message_id}")
            return

        reply_msg = MIMEText(body)
        reply_msg['Subject'] = subject
        reply_msg['From'] = self.user
        reply_msg['To'] = to

        # Add In-Reply-To if message-id header exists
        orig_msg_id = next((h['value'] for h in msg_data['payload']['headers'] if h['name'].lower() == 'message-id'), None)
        if orig_msg_id:
            reply_msg['In-Reply-To'] = orig_msg_id
            reply_msg['References'] = orig_msg_id

        with self._lock:
            try:
                smtp = self._get_smtp()
                smtp.send_message(reply_msg)
                smtp.quit()
            except Exception as e:
                logging.error(f"FOSS: Error replying to {message_id}: {e}")

    def apply_labels(self, message_id: str, label_ids: Iterable[str]):
        with self._lock:
            try:
                imap = self._get_imap()
                imap.select("INBOX")
                for label in label_ids:
                    # In IMAP, we use keywords as labels
                    imap.store(message_id, '+FLAGS', label)
                imap.logout()
            except Exception as e:
                logging.error(f"FOSS: Error applying labels to {message_id}: {e}")
