import sqlite3
import threading
from typing import List, Tuple, Any, Optional

__all__ = ['Database']

class Database:
    """
    Manages the persistent state of the application, including processed messages,
    action statistics, and activity logs.
    """
    def __init__(self, db_path='processed_messages.db'):
        """
        Initialize the database.

        Parameters:
            db_path (str): Path to the SQLite database file. Use ':memory:' for in-memory DB.
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self):
        """
        Helper to get a database connection, handles :memory: for tests and thread safety.

        Returns:
            sqlite3.Connection: A database connection.
        """
        if self.db_path == ':memory:':
            if not hasattr(self, '_memory_conn'):
                self._memory_conn = sqlite3.connect(':memory:', check_same_thread=False)
            return self._memory_conn
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        """
        Ensure the SQLite database at self.db_path contains the required schema.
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
        Determine whether a specific message has already been recorded as processed.
        
        Parameters:
            message_id (str): The unique identifier of the message to check.
            account_email (str): The account email associated with the message.
        
        Returns:
            bool: True if already processed, False otherwise.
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
        Record a message as having been processed by a specific account.

        Parameters:
            message_id (str): Message identifier.
            account_email (str): Account email address.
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
        Increment the count for a specific action and category in the stats table.

        Parameters:
            account_email (str): Account email address.
            action (str): Action name (e.g., 'trash').
            category (str): Classification category (e.g., 'SPAM').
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

    def get_stats(self) -> List[Tuple[str, str, str, int]]:
        """
        Retrieve all action statistics from the database.

        Returns:
            list: List of stat tuples (account_email, action, category, count).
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
        Log an action performed on a message to the activity_log table.

        Parameters:
            account_email (str): Account email address.
            message_id (str): Message identifier.
            action (str): Action performed.
            category (str): Category assigned.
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

    def get_recent_activity(self, limit: int = 10) -> List[Tuple[str, str, str, str, str]]:
        """
        Retrieve the most recent logged activities.

        Parameters:
            limit (int): Maximum number of activities to return.

        Returns:
            list: List of activity tuples (account_email, message_id, action, category, timestamp).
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
        Delete processed message records and activity logs older than a certain number of days.

        Parameters:
            days (int): Retention period in days.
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
