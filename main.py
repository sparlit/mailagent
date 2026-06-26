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
    """
    Bootstrap and run the mail-processing application.
    Initializes shared dependencies and starts the MailAgent monitoring loop.
    """
    setup_logging()
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        accounts = config.get_accounts()
        mail_clients = []

        for acc in accounts:
            acc_type = acc.get('type', 'gmail')
            try:
                if acc_type == 'foss':
                    client = FossMailClient(
                        imap_server=acc['imap_server'],
                        smtp_server=acc['smtp_server'],
                        email_address=acc['email'],
                        password=acc['password'],
                        imap_port=acc.get('imap_port', 993),
                        smtp_port=acc.get('smtp_port', 587)
                    )
                    mail_clients.append(client)
                else:
                    client = GmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    )
                    mail_clients.append(client)
            except Exception as e:
                if config.DRY_RUN:
                    logging.warning(f"Failed to initialize account {acc}, falling back to MockGmailClient for DRY_RUN: {e}")
                    client = MockGmailClient(
                        credentials_path=acc.get('credentials'),
                        token_path=acc.get('token')
                    )
                    mail_clients.append(client)
                else:
                    logging.error(f"Failed to initialize account {acc}: {e}")

        if not mail_clients:
            logging.error("No valid mail accounts could be initialized.")
            sys.exit(1)

        db = Database()
        classifier = EmailClassifier(rules_path=config.RULES_PATH)
        agent = MailAgent(
            mail_clients,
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
