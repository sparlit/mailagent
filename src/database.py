import sqlite3
import threading
import logging

__all__ = ['Database']

class Database:
    """
    Persistence layer for storing processed message history, action statistics, and activity logs.
    Utilizes SQLite for lightweight, reliable storage.
    """
    def __init__(self, db_path='processed_messages.db'):
        """
        Initialize the database connection and schema.

        Args:
            db_path: Path to the SQLite database file or ':memory:' for transient storage.
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self):
        """
        Helper method to create a new database connection or return the cached memory connection.

        Returns:
            A sqlite3.Connection object.
        """
        if self.db_path == ':memory:':
            if not hasattr(self, '_memory_conn'):
                self._memory_conn = sqlite3.connect(':memory:', check_same_thread=False)
            return self._memory_conn
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        """
        Initialize the database schema if it doesn't already exist.
        Tables: processed_messages, stats, activity_log.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS processed_messages (
                        message_id TEXT,
                        account_email TEXT,
                        processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (message_id, account_email)
                    )
                ''')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS stats (
                        account_email TEXT,
                        action TEXT,
                        category TEXT,
                        count INTEGER DEFAULT 0,
                        PRIMARY KEY (account_email, action, category)
                    )
                ''')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS activity_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        account_email TEXT,
                        message_id TEXT,
                        action TEXT,
                        category TEXT,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                conn.commit()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def is_processed(self, message_id: str, account_email: str) -> bool:
        """
        Check if a message has already been processed for a given account.

        Args:
            message_id: Unique message identifier.
            account_email: Email address of the account.

        Returns:
            True if processed, False otherwise.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cursor = conn.execute(
                    'SELECT 1 FROM processed_messages WHERE message_id = ? AND account_email = ?',
                    (message_id, account_email)
                )
                return cursor.fetchone() is not None
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def mark_as_processed(self, message_id: str, account_email: str) -> None:
        """
        Record a message as having been processed to prevent re-processing.

        Args:
            message_id: Unique message identifier.
            account_email: Email address of the account.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute(
                    'INSERT OR IGNORE INTO processed_messages (message_id, account_email) VALUES (?, ?)',
                    (message_id, account_email)
                )
                conn.commit()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def record_stat(self, account_email: str, action: str, category: str) -> None:
        """
        Increment the statistical counter for a specific action and category.

        Args:
            account_email: Email address of the account.
            action: Action performed (e.g., 'star').
            category: Classification category.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute('''
                    INSERT INTO stats (account_email, action, category, count)
                    VALUES (?, ?, ?, 1)
                    ON CONFLICT(account_email, action, category) DO UPDATE SET count = count + 1
                ''', (account_email, action, category))
                conn.commit()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def get_stats(self) -> list:
        """
        Retrieve all action statistics from the database.

        Returns:
            A list of tuples (account_email, action, category, count).
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cursor = conn.execute('SELECT account_email, action, category, count FROM stats')
                return cursor.fetchall()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def log_activity(self, account_email: str, message_id: str, action: str, category: str) -> None:
        """
        Append a new record to the activity log.

        Args:
            account_email: Email address of the account.
            message_id: Message identifier.
            action: Action performed.
            category: Classification category.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute('''
                    INSERT INTO activity_log (account_email, message_id, action, category)
                    VALUES (?, ?, ?, ?)
                ''', (account_email, message_id, action, category))
                conn.commit()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def record_activity(self, account_email: str, message_id: str, action: str, category: str) -> None:
        """Alias for log_activity."""
        self.log_activity(account_email, message_id, action, category)

    def get_recent_activity(self, limit: int = 10) -> list:
        """
        Fetch the most recent entries from the activity log.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            A list of activity records.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cursor = conn.execute('''
                    SELECT account_email, message_id, action, category, timestamp
                    FROM activity_log
                    ORDER BY id DESC
                    LIMIT ?
                ''', (limit,))
                return cursor.fetchall()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def cleanup_old_data(self, days: int = 30) -> None:
        """
        Delete processed message records and activity logs older than a specified threshold.

        Args:
            days: Threshold in days for data retention.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("DELETE FROM activity_log WHERE timestamp < datetime('now', '-' || ? || ' days')", (days,))
                conn.execute("DELETE FROM processed_messages WHERE processed_at < datetime('now', '-' || ? || ' days')", (days,))
                conn.commit()
            finally:
                if self.db_path != ':memory:':
                    conn.close()
