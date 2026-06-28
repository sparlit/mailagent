import time
import logging
import threading
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Iterable, Tuple, Dict, Any, Union

from .gmail_client import GmailClient, MockGmailClient
from .foss_client import FossMailClient
from .classifier import EmailClassifier
from .database import Database
from .dashboard import run_dashboard
from . import config

__all__ = ['MailAgent']

# Type alias for mail clients
MailClientType = Union[GmailClient, MockGmailClient, FossMailClient]

class MailAgent:
    """
    Industrial-grade Autonomous Mail Agent.
    Orchestrates email fetching, classification, and action execution across multiple accounts.
    """
    def __init__(self, mail_clients: List[MailClientType], classifier: EmailClassifier, db: Database, max_workers: int = 10, dry_run: Optional[bool] = None) -> None:
        """
        Initialize the MailAgent.
        
        Args:
            mail_clients: List of authenticated mail client instances.
            classifier: EmailClassifier instance for decision making.
            db: Database instance for persistence and stats.
            max_workers: Maximum threads for parallel processing.
            dry_run: If True, actions are logged but not performed.
        """
        self.mail_clients = mail_clients
        self.classifier = classifier
        self.db = db
        self.max_workers = max_workers
        self.dry_run = dry_run if dry_run is not None else config.DRY_RUN
        self._templates_cache: Optional[Dict[str, Any]] = None
        self._templates_last_loaded: float = 0

    def execute_actions(self, client: MailClientType, msg_id: str, category: str, actions: Iterable[str], message_context: Optional[Dict[str, Any]] = None) -> None:
        """
        Execute a sequence of actions on a specific email.
        
        Args:
            client: The mail client instance associated with the message.
            msg_id: Unique identifier for the message.
            category: Classification category assigned to the message.
            actions: List of action strings to perform.
            message_context: Optional full message object for template rendering.
        """
        for action in actions:
            try:
                if self.dry_run:
                    logging.info(f"[DRY RUN] Would execute action '{action}' for message {msg_id}")
                else:
                    self._perform_action(client, msg_id, action, category, message_context)

                self.db.record_stat(client.email_address, action, category)
                self.db.log_activity(client.email_address, msg_id, action, category)
            except Exception as e:
                logging.error(f"Failed to execute action {action} on {msg_id}: {e}")

    def _perform_action(self, client: MailClientType, msg_id: str, action: str, category: str, context: Optional[Dict[str, Any]]) -> None:
        """Internal router for mailbox actions."""
        if action == 'trash':
            client.move_to_trash(msg_id)
        elif action == 'label':
            client.apply_labels(msg_id, [category])
        elif action == 'mark_read':
            client.mark_as_read(msg_id)
        elif action == 'archive':
            client.archive(msg_id)
        elif action == 'star':
            client.star(msg_id)
        elif action == 'unstar':
            client.unstar(msg_id)
        elif action == 'mark_important':
            client.mark_important(msg_id)
        elif action.startswith('forward:'):
            to_email = action.split(':', 1)[1]
            if hasattr(client, 'forward_message'):
                client.forward_message(msg_id, to_email)
        elif action.startswith('reply:'):
            template_id = action.split(':', 1)[1]
            self._handle_reply_action(client, msg_id, template_id, context)
        logging.info(f"Action '{action}' executed for {msg_id}")

    def _get_templates(self) -> Dict[str, Any]:
        """Load templates with 60-second caching."""
        templates_path = 'templates/replies.json'
        now = time.time()
        if self._templates_cache is None or (now - self._templates_last_loaded > 60):
            if os.path.exists(templates_path):
                try:
                    with open(templates_path, 'r') as f:
                        self._templates_cache = json.load(f)
                        self._templates_last_loaded = now
                except Exception as e:
                    logging.error(f"Error loading templates: {e}")
                    return {}
            else:
                return {}
        return self._templates_cache or {}

    def _handle_reply_action(self, client: MailClientType, msg_id: str, template_id: str, context: Optional[Dict[str, Any]] = None) -> None:
        """Render template and send reply."""
        try:
            templates = self._get_templates()
            template = templates.get(template_id)
            if not template:
                logging.error(f"Template '{template_id}' not found.")
                return

            msg = context or client.get_message(msg_id)
            headers = {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', [])}
            orig_subject = headers.get('subject', '(no subject)')

            reply_subject = template['subject'].format(subject=orig_subject)
            reply_body = template['body']

            client.send_reply(msg_id, reply_subject, reply_body)
        except Exception as e:
            logging.error(f"Error handling reply action for {msg_id}: {e}")

    def process_message(self, client: MailClientType, msg_meta: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        """Process a single email: classify, act, and record."""
        msg_id = msg_meta['id']
        if self.db.is_processed(msg_id, account_email=client.email_address):
            return msg_id, None

        try:
            message = client.get_message(msg_id)
            # Ensure body text is available for classification
            if 'body_text' not in message:
                message['body_text'] = client._get_body_text(message.get('payload', {}))

            category, actions = self.classifier.classify(message)
            logging.info(f"Message {msg_id} in {client.email_address} -> {category}")

            if actions:
                self.execute_actions(client, msg_id, category, actions, message_context=message)

            self.db.mark_as_processed(msg_id, account_email=client.email_address)
            return msg_id, category
        except Exception as e:
            logging.error(f"Error processing message {msg_id}: {e}")
            return msg_id, None

    def run_once(self) -> None:
        """Perform one scan of all mail accounts in parallel."""
        all_tasks = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for client in self.mail_clients:
                try:
                    messages = client.list_unread_messages()
                    if not messages:
                        continue

                    limit = config.MAX_MESSAGES_PER_CYCLE
                    if len(messages) > limit:
                        logging.warning(f"Throttling {client.email_address}: processing {limit}/{len(messages)}")
                        messages = messages[:limit]

                    for msg in messages:
                        all_tasks.append(executor.submit(self.process_message, client, msg))
                except Exception as e:
                    logging.error(f"Error listing messages for {client.email_address}: {e}")

            for future in as_completed(all_tasks):
                try:
                    future.result()
                except Exception as e:
                    logging.error(f"Worker task failed: {e}")

    def run_forever(self, interval: int = 60, start_dashboard: Optional[bool] = None) -> None:
        """Continuous execution loop."""
        should_start_dashboard = start_dashboard if start_dashboard is not None else config.DASHBOARD_ENABLED
        if should_start_dashboard:
            threading.Thread(target=run_dashboard, kwargs={'port': config.DASHBOARD_PORT}, daemon=True).start()

        logging.info(f"MailAgent active. Loop interval: {interval}s. Dry Run: {self.dry_run}")
        while True:
            try:
                self.classifier.reload_rules()
                self.db.cleanup_old_data(days=config.DB_RETENTION_DAYS)
                self.run_once()
            except Exception as e:
                logging.error(f"MailAgent cycle error: {e}")
            time.sleep(interval)
