import time
import logging
import threading
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from .gmail_client import GmailClient
from .classifier import EmailClassifier
from .database import Database
from .dashboard import run_dashboard
from . import config

__all__ = ['MailAgent']

from typing import List, Optional, Iterable, Tuple, Dict, Any

class MailAgent:
    """
    Main agent responsible for coordinating the email processing workflow.
    It polls multiple Gmail accounts, classifies messages, and executes actions based on rules.
    """
    def __init__(self, gmail_clients: List[GmailClient], classifier: EmailClassifier, db: Database, max_workers: int = 10, dry_run: Optional[bool] = None) -> None:
        """
        Initialize the MailAgent.

        Args:
            gmail_clients (List[GmailClient]): List of authenticated Gmail client instances.
            classifier (EmailClassifier): The classifier used to categorize emails.
            db (Database): Database instance for persistence and stat tracking.
            max_workers (int): Maximum threads for parallel message processing.
            dry_run (Optional[bool]): If True, no real actions will be taken on Gmail.
        """
        self.gmail_clients = gmail_clients
        self.classifier = classifier
        self.db = db
        self.max_workers = max_workers
        self.dry_run = dry_run if dry_run is not None else config.DRY_RUN
        self._templates_cache = None
        self._templates_last_loaded = 0

    def execute_actions(self, client: GmailClient, msg_id: str, category: str, actions: Iterable[str], message_context: Optional[Dict[str, Any]] = None) -> None:
        """
        Execute a sequence of mailbox actions for a specific message.

        Args:
            client (GmailClient): The Gmail client instance for the account.
            msg_id (str): The ID of the message to act upon.
            category (str): The classification category of the message.
            actions (Iterable[str]): A list of action strings to perform (e.g., 'star', 'archive').
            message_context (Optional[Dict[str, Any]]): Full message data for context-aware actions like 'reply'.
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

                # Record statistic and log activity
                self.db.record_stat(client.email_address, action, category)
                self.db.log_activity(client.email_address, msg_id, action, category)
            except Exception as e:
                logging.error(f"Failed to execute action {action} on {msg_id}: {e}")

    def _get_templates(self) -> Dict[str, Any]:
        """
        Load reply templates from 'templates/replies.json' with 60-second caching.

        Returns:
            Dict[str, Any]: Dictionary of templates indexed by template_id.
        """
        templates_path = 'templates/replies.json'
        now = time.time()
        # Cache for 60 seconds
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

    def _handle_reply_action(self, client: GmailClient, msg_id: str, template_id: str, message_context: Optional[Dict[str, Any]] = None) -> None:
        """
        Helper method to handle the 'reply' action using templates.

        Args:
            client (GmailClient): Gmail client instance.
            msg_id (str): ID of the original message.
            template_id (str): ID of the template to use for the reply.
            message_context (Optional[Dict[str, Any]]): Original message metadata.
        """
        try:
            templates = self._get_templates()
            template = templates.get(template_id)
            if not template:
                logging.error(f"Template '{template_id}' not found.")
                return

            # Get original message for context (subject)
            msg = message_context or client.get_message(msg_id)
            headers = {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', [])}
            orig_subject = headers.get('subject', '(no subject)')

            reply_subject = template['subject'].format(subject=orig_subject)
            reply_body = template['body']

            client.send_reply(msg_id, reply_subject, reply_body)
        except Exception as e:
            logging.error(f"Error handling reply action for {msg_id}: {e}")

    def process_message(self, gmail_client: GmailClient, msg_meta: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        """
        Process a single message: classification, action execution, and marking as processed.

        Args:
            gmail_client (GmailClient): Gmail client for the message's account.
            msg_meta (Dict[str, Any]): Basic message metadata (containing 'id').

        Returns:
            Tuple[str, Optional[str]]: A tuple of (message_id, category_name).
        """
        msg_id = msg_meta['id']

        if self.db.is_processed(msg_id, account_email=gmail_client.email_address):
            logging.info(f"Message {msg_id} already processed for {gmail_client.email_address}. Skipping.")
            return msg_id, None

        try:
            message = gmail_client.get_message(msg_id)
            # Extract body text for more accurate classification
            message['body_text'] = gmail_client._get_body_text(message.get('payload', {}))

            category, actions = self.classifier.classify(message)
            logging.info(f"Message {msg_id} in {gmail_client.email_address} classified as: {category} with actions: {actions}")

            if actions:
                self.execute_actions(gmail_client, msg_id, category, actions, message_context=message)

            self.db.mark_as_processed(msg_id, account_email=gmail_client.email_address)
            return msg_id, category
        except Exception as e:
            logging.error(f"Error processing message {msg_id}: {e}")
            return msg_id, None

    def run_once(self) -> None:
        """
        Perform a single polling and processing cycle across all configured Gmail accounts.
        Utilizes a ThreadPoolExecutor for parallel processing of messages.
        """
        all_tasks = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for client in self.gmail_clients:
                logging.info(f"Checking for unread messages in account: {client.email_address}")
                try:
                    messages = client.list_unread_messages()
                    if not messages:
                        logging.info(f"No unread messages found for {client.email_address}")
                        continue

                    # Implement MAX_MESSAGES_PER_CYCLE limit
                    limit = config.MAX_MESSAGES_PER_CYCLE
                    to_process = messages[:limit]
                    if len(messages) > limit:
                        logging.warning(f"Found {len(messages)} messages for {client.email_address}, but limiting to {limit} per cycle.")

                    for msg in to_process:
                        all_tasks.append(executor.submit(self.process_message, client, msg))
                except Exception as e:
                    logging.error(f"Error listing messages for {client.email_address}: {e}")

            for future in as_completed(all_tasks):
                try:
                    msg_id, category = future.result()
                    if category:
                        logging.info(f"Finished processing message {msg_id}")
                except Exception as e:
                    logging.error(f"Task generated an exception: {e}")

    def run_forever(self, interval: int = 60, start_dashboard: Optional[bool] = None) -> None:
        """
        Continuously run the agent at specified intervals.

        Args:
            interval (int): Seconds to wait between polling cycles.
            start_dashboard (Optional[bool]): If True, start the web dashboard in a daemon thread.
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
