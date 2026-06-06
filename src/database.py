import sqlite3
import threading

__all__ = ['Database']

class Database:
    def __init__(self, db_path='processed_messages.db'):
        """
        Initialize the Database handler.

        Args:
            db_path (str): Path to the SQLite database file. Defaults to 'processed_messages.db'.
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self):
        """
        Helper to get a database connection. Handles :memory: for tests by maintaining
         a persistent connection for the instance.

        Returns:
            sqlite3.Connection: A connection to the database.
        """
        if self.db_path == ':memory:':
            if not hasattr(self, '_memory_conn'):
                self._memory_conn = sqlite3.connect(':memory:', check_same_thread=False)
            return self._memory_conn
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        """
        Ensure the SQLite database contains the required schema.
        Creates tables: processed_messages, stats, and activity_log if they don't exist.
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

    def is_processed(self, message_id, account_email):
        """
        Check if a message has already been processed for a given account.
        
        Args:
            message_id (str): The unique Gmail message ID.
            account_email (str): The email address of the account.

        Returns:
            bool: True if processed, False otherwise.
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

    def mark_as_processed(self, message_id, account_email):
        """
        Record a message as processed.

        Args:
            message_id (str): The unique Gmail message ID.
            account_email (str): The email address of the account.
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

    def record_stat(self, account_email, action, category):
        """
        Increment the count for a given action and category for an account.

        Args:
            account_email (str): The email address of the account.
            action (str): The action performed.
            category (str): The classification category.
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

    def get_stats(self):
        """
        Retrieve all action statistics.

        Returns:
            list: A list of tuples (account_email, action, category, count).
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cursor = conn.execute('SELECT account_email, action, category, count FROM stats')
                return cursor.fetchall()
            finally:
                if self.db_path != ':memory:':
                    conn.close()

    def log_activity(self, account_email, message_id, action, category):
        """
        Log a specific agent action to the activity log.

        Args:
            account_email (str): The email address of the account.
            message_id (str): The unique Gmail message ID.
            action (str): The action performed.
            category (str): The classification category.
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

    def record_activity(self, account_email, message_id, action, category):
        """
        Alias for log_activity to maintain backward compatibility.
        """
        self.log_activity(account_email, message_id, action, category)

    def get_recent_activity(self, limit=10):
        """
        Retrieve the most recent activity logs.

        Args:
            limit (int): Maximum number of records to return.

        Returns:
            list: A list of tuples containing activity data.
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

    def cleanup_old_data(self, days=30):
        """
        Delete processed messages and activity logs older than the specified days.

        Args:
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
