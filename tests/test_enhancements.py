import pytest
from src.gmail_client import GmailClient, MockGmailClient
from src.classifier import EmailClassifier
from src.agent import MailAgent
from src.database import Database

def test_attachment_extraction():
    payload = {
        'parts': [
            {'filename': 'invoice.pdf', 'mimeType': 'application/pdf'},
            {'parts': [{'filename': 'receipt.png', 'mimeType': 'image/png'}]}
        ]
    }
    filenames = GmailClient._get_attachments_info(payload)
    assert 'invoice.pdf' in filenames
    assert 'receipt.png' in filenames

def test_classifier_with_attachments():
    import os
    import json
    rules = {
        "ATTACHMENT": {
            "patterns": ["invoice\\.pdf"],
            "actions": ["label"]
        }
    }
    with open('test_rules.json', 'w') as f:
        json.dump(rules, f)

    classifier = EmailClassifier('test_rules.json')
    message = {
        'snippet': 'No mention in snippet',
        'payload': {
            'headers': [{'name': 'From', 'value': 'someone@example.com'}],
            'parts': [{'filename': 'invoice.pdf', 'mimeType': 'application/pdf'}]
        }
    }
    category, actions = classifier.classify(message)
    assert category == 'ATTACHMENT'
    assert 'label' in actions

    os.remove('test_rules.json')

def test_mark_unimportant_action():
    db = Database(':memory:')
    client = MockGmailClient()
    agent = MailAgent([client], EmailClassifier(), db, dry_run=False)
    agent.execute_actions(client, 'msg123', 'WORK', ['mark_unimportant'])
    stats = db.get_stats()
    assert any(s[1] == 'mark_unimportant' for s in stats)

def test_send_reply_mock():
    client = MockGmailClient()
    client.send_reply('msg1', 'Re: Hello', 'Thank you')
