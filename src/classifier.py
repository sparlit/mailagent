import re
import json
import os
import logging
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from .gmail_client import GmailClient
from . import config

__all__ = ['EmailClassifier']

from typing import Dict, Any, List, Tuple, Optional

class EmailClassifier:
    """
    Classifies emails based on pre-defined regex rules and a machine learning fallback.
    """
    def __init__(self, rules_path: str = 'rules.json') -> None:
        """
        Initialize the classifier.

        Args:
            rules_path: Path to the JSON file containing classification rules.
        """
        self.rules_path = rules_path
        self.rules = self._load_rules()
        self.ml_model = self._train_fallback_model()

    def _load_rules(self) -> Dict[str, Any]:
        """
        Load and compile email classification rules from the configured JSON file.

        Returns:
            A dictionary of compiled rules grouped by category.
        """
        compiled_rules = {}
        if os.path.exists(self.rules_path):
            try:
                with open(self.rules_path, 'r') as f:
                    raw_rules = json.load(f)
                    for category, config_data in raw_rules.items():
                        patterns = [re.compile(p, re.I) for p in config_data.get('patterns', [])]
                        header_rules = []
                        for hr in config_data.get('header_rules', []):
                            header_rules.append({
                                'name': hr['name'].lower(),
                                'pattern': re.compile(hr['pattern'], re.I)
                            })

                        compiled_rules[category] = {
                            'patterns': patterns,
                            'header_rules': header_rules,
                            'actions': config_data.get('actions', [])
                        }
            except Exception as e:
                logging.error(f"Error loading rules from {self.rules_path}: {e}")
        return compiled_rules

    def _train_fallback_model(self) -> Optional[Pipeline]:
        """
        Train a Naive Bayes model using patterns from rules.json as a fallback.

        Returns:
            A scikit-learn Pipeline or None if training data is insufficient.
        """
        training_data = []
        labels = []

        if not os.path.exists(self.rules_path):
            return None

        try:
            with open(self.rules_path, 'r') as f:
                raw_rules = json.load(f)
                for category, config_data in raw_rules.items():
                    for pattern in config_data.get('patterns', []):
                        clean_pattern = pattern.replace('(', '').replace(')', '').replace('|', ' ').replace('.*', ' ')
                        training_data.append(clean_pattern)
                        labels.append(category)
        except Exception as e:
            logging.error(f"Error reading rules for ML training: {e}")
            return None

        if not training_data or len(set(labels)) < 2:
            return None

        pipeline = Pipeline([
            ('vectorizer', CountVectorizer()),
            ('clf', MultinomialNB())
        ])

        try:
            pipeline.fit(training_data, labels)
            logging.info("Fallback ML model trained successfully.")
            return pipeline
        except Exception as e:
            logging.error(f"Failed to train fallback ML model: {e}")
            return None

    def reload_rules(self) -> None:
        """
        Reload rules from disk and retrain the ML fallback model.
        """
        logging.info(f"Reloading rules from {self.rules_path}")
        self.rules = self._load_rules()
        self.ml_model = self._train_fallback_model()

    def classify(self, message: Dict[str, Any]) -> Tuple[str, List[str]]:
        """
        Determine the classification category and actions for a message.
        Priority: 1. Header Rules, 2. Regex Patterns, 3. ML Fallback.

        Args:
            message: Dictionary containing message data (snippet, headers, body_text).

        Returns:
            A tuple containing (category_name, list_of_actions).
        """
        snippet = message.get('snippet', '')
        payload = message.get('payload', {})
        headers = payload.get('headers', [])

        header_dict = {h['name'].lower(): h['value'] for h in headers}
        subject = header_dict.get('subject', '')
        sender = header_dict.get('from', '')

        body = message.get('body_text')
        if not body:
            body = GmailClient._get_body_text(payload)

        text_to_analyze = f"{subject} {snippet} {body}".strip()

        # 1. Check Header Rules and 2. General Patterns
        for category, cat_config in self.rules.items():
            for hr in cat_config.get('header_rules', []):
                val = header_dict.get(hr['name'])
                if val and hr['pattern'].search(val):
                    return category, cat_config['actions']

            for pattern in cat_config['patterns']:
                if pattern.search(sender) or pattern.search(text_to_analyze):
                    return category, cat_config['actions']

        # 3. ML Fallback
        if self.ml_model:
            try:
                probs = self.ml_model.predict_proba([text_to_analyze])[0]
                max_prob = max(probs)
                if max_prob > config.ML_CONFIDENCE_THRESHOLD:
                    category = self.ml_model.classes_[probs.argmax()]
                    logging.info(f"ML Fallback: Classified message as {category} with confidence {max_prob:.2f}")
                    return category, self.rules[category]['actions']
            except Exception as e:
                logging.error(f"ML Fallback failed: {e}")

        return 'INBOX', []
