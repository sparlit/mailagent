import time
import logging
import threading
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from .classifier import EmailClassifier
from .database import Database
from .dashboard import run_dashboard
from . import config

__all__ = ['MailAgent']

from typing import List, Optional, Iterable, Tuple, Dict, Any

class MailAgent:
    """
    An autonomous agent that processes emails from multiple accounts.
    It handles polling, classification, and execution of automated actions.
    """
    def __init__(self, mail_clients: List[Any], classifier: EmailClassifier, db: Database, max_workers: int = 10, dry_run: Optional[bool] = None) -> None:
        """
        Initialize the MailAgent.

        Args:
            mail_clients: List of mail client instances (GmailClient or FossMailClient) to monitor.
            classifier: EmailClassifier for determining categories and actions.
            db: Database instance for persistence and logging.
            max_workers: Maximum threads for parallel processing.
            dry_run: If True, skip destructive actions.
        """
        self.mail_clients = mail_clients
        self.classifier = classifier
        self.db = db
        self.max_workers = max_workers
        self.dry_run = dry_run if dry_run is not None else config.DRY_RUN
        self._templates_cache = None
        self._templates_last_loaded = 0

    def execute_actions(self, client: Any, msg_id: str, category: str, actions: Iterable[str], message_context: Optional[Dict[str, Any]] = None) -> None:
        """
        Execute a list of actions for a specific message.

        Args:
            client: The mail client instance associated with the account.
            msg_id: The ID of the message to act upon.
            category: The classification category assigned to the message.
            actions: An iterable of action strings (e.g., 'star', 'archive').
            message_context: Optional full message object for context (used in replies).
        """
        for action in actions:
            try:
                if self.dry_run:
                    logging.info(f"[DRY RUN] Would execute action '{action}' for message {msg_id}")
                else:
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
                        client.forward_message(msg_id, to_email)
                    elif action.startswith('reply:'):
                        template_id = action.split(':', 1)[1]
                        self._handle_reply_action(client, msg_id, template_id, message_context)

                    logging.info(f"Action '{action}' executed for {msg_id}")

                self.db.record_stat(client.email_address, action, category)
                self.db.log_activity(client.email_address, msg_id, action, category)
            except Exception as e:
                logging.error(f"Failed to execute action {action} on {msg_id}: {e}")

    def _get_templates(self) -> Dict[str, Any]:
        """
        Load reply templates from the templates directory with caching.

        Returns:
            A dictionary mapping template IDs to template definitions.
        """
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

    def _handle_reply_action(self, client: Any, msg_id: str, template_id: str, message_context: Optional[Dict[str, Any]] = None) -> None:
        """
        Internal helper to handle the 'reply' action using templates.

        Args:
            client: Mail client instance.
            msg_id: ID of message being replied to.
            template_id: ID of the template to use.
            message_context: Context of the original message.
        """
        try:
            templates = self._get_templates()
            template = templates.get(template_id)
            if not template:
                logging.error(f"Template '{template_id}' not found.")
                return

            msg = message_context or client.get_message(msg_id)
            headers = {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', [])}
            orig_subject = headers.get('subject', '(no subject)')

            reply_subject = template['subject'].format(subject=orig_subject)
            reply_body = template['body']

            client.send_reply(msg_id, reply_subject, reply_body)
        except Exception as e:
            logging.error(f"Error handling reply action for {msg_id}: {e}")

    def process_message(self, mail_client: Any, msg_meta: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        """
        Process a single message: classification -> actions -> mark as processed.

        Args:
            mail_client: The client instance for the account.
            msg_meta: Metadata for the message (containing 'id').

        Returns:
            A tuple of (message_id, category).
        """
        msg_id = msg_meta['id']

        if self.db.is_processed(msg_id, account_email=mail_client.email_address):
            logging.info(f"Message {msg_id} already processed for {mail_client.email_address}. Skipping.")
            return msg_id, None

        try:
            message = mail_client.get_message(msg_id)
            if 'body_text' not in message:
                message['body_text'] = mail_client._get_body_text(message.get('payload', {}))

            category, actions = self.classifier.classify(message)
            logging.info(f"Message {msg_id} in {mail_client.email_address} classified as: {category} with actions: {actions}")

            if actions:
                self.execute_actions(mail_client, msg_id, category, actions, message_context=message)

            self.db.mark_as_processed(msg_id, account_email=mail_client.email_address)
            return msg_id, category
        except Exception as e:
            logging.error(f"Error processing message {msg_id}: {e}")
            return msg_id, None

    def run_once(self) -> None:
        """
        Perform a single polling and processing cycle across all accounts in parallel.
        """
        all_tasks = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for client in self.mail_clients:
                logging.info(f"Checking for unread messages in account: {client.email_address}")
                try:
                    messages = client.list_unread_messages()
                    if not messages:
                        logging.info(f"No unread messages found for {client.email_address}")
                        continue

                    limit = config.MAX_MESSAGES_PER_CYCLE
                    to_process = messages[:limit]
                    if len(messages) > limit:
                        logging.warning(f"Found {len(messages)} messages for {client.email_address}, limiting to {limit} per cycle.")

                    for msg in to_process:
                        all_tasks.append(executor.submit(self.process_message, client, msg))
                except Exception as e:
                    logging.error(f"Error listing messages for {client.email_address}: {e}")

            for future in as_completed(all_tasks):
                try:
                    msg_id, category = future.result()
                    if category:
                        logging.debug(f"Finished processing message {msg_id}")
                except Exception as e:
                    logging.error(f"Task generated an exception: {e}")

    def run_forever(self, interval: int = 60, start_dashboard: Optional[bool] = None) -> None:
        """
        Start the infinite monitoring loop.

        Args:
            interval: Seconds to wait between polling cycles.
            start_dashboard: Whether to launch the web dashboard thread.
        """
        should_start_dashboard = start_dashboard if start_dashboard is not None else config.DASHBOARD_ENABLED
        if should_start_dashboard:
            logging.info(f"Starting Dashboard thread on port {config.DASHBOARD_PORT}...")
            dashboard_thread = threading.Thread(
                target=run_dashboard,
                kwargs={'port': config.DASHBOARD_PORT},
                daemon=True
            )
            dashboard_thread.start()

        logging.info(f"Starting MailAgent loop (Dry Run: {self.dry_run})...")
        while True:
            try:
                self.classifier.reload_rules()
                self.db.cleanup_old_data(days=config.DB_RETENTION_DAYS)
                self.run_once()
            except Exception as e:
                logging.error(f"Error in MailAgent loop: {e}")

            logging.info(f"Sleeping for {interval} seconds...")
            time.sleep(interval)
