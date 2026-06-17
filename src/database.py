import sqlite3
import threading

__all__ = ['Database']

class Database:
    """
    Handles SQLite persistence for tracking processed messages, action statistics, and activity logs.
    Ensures thread-safety using a threading.Lock.
    """
    def __init__(self, db_path='processed_messages.db'):
        """
        Initialize the database and ensure the schema is up-to-date.

        Args:
            db_path (str): Path to the SQLite database file or ':memory:' for transient storage.
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self):
        """
        Create and return a new SQLite connection.
        For ':memory:' databases, it returns a cached connection to maintain data across calls.

        Returns:
            sqlite3.Connection: The active database connection.
        """
        if self.db_path == ':memory:':
            if not hasattr(self, '_memory_conn'):
                self._memory_conn = sqlite3.connect(':memory:', check_same_thread=False)
            return self._memory_conn
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        """
        Ensure the SQLite database at self.db_path contains the required schema for the application.
        Initializes 'processed_messages', 'stats', and 'activity_log' tables.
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
        Determine whether a specific message has already been recorded as processed for the given account.

        Args:
            message_id (str): The unique identifier of the message.
            account_email (str): The email address of the account being polled.

        Returns:
            bool: True if the message has already been processed, False otherwise.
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
        Record a message as processed in the database.

        Args:
            message_id (str): The unique identifier of the message.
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
        Increment the usage count for a specific action/category combination in the stats table.

        Args:
            account_email (str): The account associated with the action.
            action (str): The name of the action performed.
            category (str): The category assigned to the message.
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
        Retrieve all action statistics from the database.

        Returns:
            List[Tuple]: A list of (account_email, action, category, count) tuples.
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
        Log a specific action performed on a message to the activity_log table for auditing.

        Args:
            account_email (str): The account associated with the message.
            message_id (str): The ID of the message.
            action (str): The name of the action performed.
            category (str): The category assigned to the message.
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
        Retrieve the most recent entries from the activity log.

        Args:
            limit (int): The maximum number of entries to return.

        Returns:
            List[Tuple]: A list of (account_email, message_id, action, category, timestamp) tuples.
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
        Remove data older than the specified number of days from activity_log and processed_messages.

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
