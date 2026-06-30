import sys
import logging
import signal
from src.gmail_client import GmailClient, MockGmailClient
from src.foss_client import FossMailClient
from src.classifier import EmailClassifier
from src.agent import MailAgent
from src.database import Database
from src.logger import setup_logging
from src import config

def signal_handler(sig, frame):
    logging.info("Interrupt received, shutting down gracefully...")
    sys.exit(0)

def main():
    """Bootstrap and run the mail-processing application."""
    setup_logging()
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        accounts = config.get_accounts()
        clients = []

        for acc in accounts:
            try:
                if acc.get('type') == 'foss':
                    client = FossMailClient(
                        email_address=acc.get('email'),
                        password=acc.get('password'),
                        imap_server=acc.get('imap_server'),
                        smtp_server=acc.get('smtp_server'),
                        imap_port=acc.get('imap_port', 993),
                        smtp_port=acc.get('smtp_port', 587)
                    )
                    clients.append(client)
                else:
                    try:
                        client = GmailClient(
                            credentials_path=acc.get('credentials'),
                            token_path=acc.get('token')
                        )
                        clients.append(client)
                    except Exception as e:
                        if config.DRY_RUN:
                            logging.warning(f"Falling back to MockGmailClient for {acc.get('email', 'unknown')}: {e}")
                            clients.append(MockGmailClient(token_path=acc.get('token', 'token.json')))
                        else:
                            logging.error(f"Failed to initialize Gmail account {acc.get('email', 'unknown')}: {e}")
            except Exception as e:
                logging.error(f"Error initializing account {acc}: {e}")

        if not clients:
            logging.error("No valid mail accounts could be initialized. Exiting.")
            sys.exit(1)

        db = Database()
        classifier = EmailClassifier(rules_path=config.RULES_PATH)
        agent = MailAgent(
            gmail_clients=clients,
            classifier=classifier,
            db=db,
            max_workers=config.MAX_WORKERS,
            dry_run=config.DRY_RUN
        )

        agent.run_forever(
            interval=config.CHECK_INTERVAL,
            start_dashboard=config.DASHBOARD_ENABLED
        )
    except Exception as e:
        logging.error(f"An unexpected error occurred: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
