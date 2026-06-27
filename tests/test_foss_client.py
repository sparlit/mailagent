import pytest
from src.foss_client import FossMailClient
from unittest.mock import MagicMock, patch

@pytest.fixture
def foss_client():
    return FossMailClient(
        imap_server="imap.example.com",
        smtp_server="smtp.example.com",
        email_address="test@example.com",
        password="password"
    )

def test_foss_client_init(foss_client):
    assert foss_client.email_address == "test@example.com"
    assert foss_client.imap_server == "imap.example.com"

@patch('imaplib.IMAP4_SSL')
def test_list_unread_messages(mock_imap, foss_client):
    mock_conn = MagicMock()
    mock_imap.return_value = mock_conn
    mock_conn.login.return_value = ('OK', [b'Logged in'])
    mock_conn.select.return_value = ('OK', [b'123'])
    mock_conn.search.return_value = ('OK', [b'1 2 3'])

    messages = foss_client.list_unread_messages()

    assert len(messages) == 3
    assert messages[0]['id'] == '1'
    mock_conn.logout.assert_called_once()

@patch('imaplib.IMAP4_SSL')
def test_get_message(mock_imap, foss_client):
    mock_conn = MagicMock()
    mock_imap.return_value = mock_conn

    raw_email = b"From: sender@example.com\r\nSubject: Test Subject\r\n\r\nTest Body"
    mock_conn.fetch.return_value = ('OK', [(b'1', raw_email)])

    msg = foss_client.get_message('1')

    assert msg['id'] == '1'
    assert msg['body_text'] == "Test Body"
    assert any(h['name'] == 'Subject' and h['value'] == 'Test Subject' for h in msg['payload']['headers'])

@patch('smtplib.SMTP')
@patch('imaplib.IMAP4_SSL')
def test_send_reply(mock_imap, mock_smtp, foss_client):
    mock_imap_conn = MagicMock()
    mock_imap.return_value = mock_imap_conn
    raw_email = b"From: sender@example.com\r\nSubject: Test Subject\r\nMessage-ID: <123@example.com>\r\n\r\nTest Body"
    mock_imap_conn.fetch.return_value = ('OK', [(b'1', raw_email)])

    mock_smtp_conn = MagicMock()
    mock_smtp.return_value.__enter__.return_value = mock_smtp_conn

    foss_client.send_reply('1', 'Re: Test Subject', 'Reply body')

    mock_smtp_conn.login.assert_called_with("test@example.com", "password")
    mock_smtp_conn.send_message.assert_called_once()
    sent_msg = mock_smtp_conn.send_message.call_args[0][0]
    assert sent_msg['To'] == 'sender@example.com'
    assert sent_msg['Subject'] == 'Re: Test Subject'
    assert sent_msg['In-Reply-To'] == '<123@example.com>'
