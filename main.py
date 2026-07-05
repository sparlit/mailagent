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
    
    Initializes logging and signal handlers for graceful shutdown, loads configured Gmail accounts and constructs shared dependencies (database and email classifier). Attempts to initialize a Gmail client for each account, logging failures per-account; if no clients are successfully created, exits with status 1. Constructs and starts the MailAgent's continuous processing loop using configured check interval and dashboard option. On any other unexpected initialization error, logs the error and exits with status 1.
    """
    setup_logging()
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        accounts = config.get_accounts()
        gmail_clients = []

        for acc in accounts:
            try:
                if acc.get('type') == 'foss':
                    client = FossMailClient(
                        host=acc.get('host'),
                        port=acc.get('port', 993),
                        user=acc.get('user'),
                        password=acc.get('password'),
                        ssl=acc.get('ssl', True)
                    )
                else:
                    client = GmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    )
                gmail_clients.append(client)
            except Exception as e:
                if config.DRY_RUN:
                    logging.warning(f"Failed to initialize account {acc}, falling back to Mock client for DRY_RUN: {e}")
                    if acc.get('type') == 'foss':
                        client = MockFossMailClient(
                            host=acc.get('host'),
                            port=acc.get('port', 993),
                            user=acc.get('user'),
                            password=acc.get('password'),
                            ssl=acc.get('ssl', True)
                        )
                    else:
                        client = MockGmailClient(
                            credentials_path=acc.get('credentials'),
                            token_path=acc.get('token')
                        )
                    gmail_clients.append(client)
                else:
                    logging.error(f"Failed to initialize account {acc}: {e}")

        if not gmail_clients:
            logging.error("No valid mail accounts could be initialized. Please check your credentials and configuration.")
            logging.error("Refer to README.md for setup instructions and environment variable configuration.")
            sys.exit(1)

        db = Database()
        classifier = EmailClassifier(rules_path=config.RULES_PATH)
        agent = MailAgent(
            gmail_clients,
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
