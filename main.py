import sys
import logging
import signal
from src.gmail_client import GmailClient, MockGmailClient
from src.foss_client import FossMailClient, MockFossMailClient
from src.classifier import EmailClassifier
from src.agent import MailAgent
from src.database import Database
from src.logger import setup_logging
from src import config

def signal_handler(sig, frame):
    logging.info("Interrupt received, shutting down gracefully...")
    sys.exit(0)

def main():
    """
    Bootstrap and run the mail-processing application.
    
    Initializes logging and signal handlers for graceful shutdown, loads configured mail accounts
    and constructs shared dependencies (database and email classifier). Attempts to initialize
    a mail client for each account (GmailClient or FossMailClient), logging failures per-account.
    Constructs and starts the MailAgent's continuous processing loop using configured check
    interval and dashboard option.
    """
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
                        imap_server=acc.get('imap_server'),
                        imap_user=acc.get('imap_user'),
                        imap_password=acc.get('imap_password'),
                        smtp_server=acc.get('smtp_server'),
                        smtp_port=acc.get('smtp_port', 587)
                    )
                else:
                    client = GmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    )
                clients.append(client)
            except Exception as e:
                if config.DRY_RUN:
                    logging.warning(f"Failed to initialize account {acc}, falling back to MockClient for DRY_RUN: {e}")
                    if acc.get('type') == 'foss':
                        client = MockFossMailClient(imap_user=acc.get('imap_user'))
                    else:
                        client = MockGmailClient(
                            credentials_path=acc.get('credentials'),
                            token_path=acc.get('token')
                        )
                    clients.append(client)
                else:
                    logging.error(f"Failed to initialize account {acc}: {e}")

        if not clients:
            logging.error("No valid mail accounts could be initialized. Please check your credentials and configuration.")
            sys.exit(1)

        db = Database()
        classifier = EmailClassifier(rules_path=config.RULES_PATH)
        agent = MailAgent(
            clients,
            classifier,
            db,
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
