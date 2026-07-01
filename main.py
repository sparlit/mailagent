import sys
import logging
import signal
from src.gmail_client import GmailClient, MockGmailClient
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
                    from src.foss_client import FossMailClient
                    client = FossMailClient(
                        host=acc.get('host'),
                        user=acc.get('user'),
                        password=acc.get('password'),
                        port=acc.get('port'),
                        use_ssl=acc.get('use_ssl', True)
                    )
                else:
                    client = GmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    )
                clients.append(client)
            except Exception as e:
                if config.DRY_RUN:
                    logging.warning(f"Failed to initialize account {acc}, falling back to MockGmailClient for DRY_RUN: {e}")
                    clients.append(MockGmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    ))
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
