"""
Fraud detection engine using Rule-based logic and Isolation Forest ML.
"""

from typing import List
from datetime import datetime, timedelta, timezone
from sklearn.ensemble import IsolationForest
import numpy as np

class FraudDetectionService:
    def __init__(self):
        print("Initializing ML Fraud Detection Service...")
        # Train baseline IsolationForest for Amount anomaly detection
        # Realistic baseline transactions: $5 to $500 mostly, some $1000 bounds.
        np.random.seed(42)
        normal_data = np.random.normal(150, 100, 1000)
        # Add some slight heavy tails, clip to positive
        normal_data = np.clip(normal_data, 5, 2000)
        
        # IsolationForest expects 2D array
        self.X_train = normal_data.reshape(-1, 1)
        
        self.model = IsolationForest(
            n_estimators=100,
            max_samples='auto',
            contamination=0.05, # Expecting 5% anomalies
            random_state=42
        )
        # Fit baseline model
        self.model.fit(self.X_train)
        # Only amounts above this can be flagged by the model (see evaluate_transaction).
        self.median_amount = float(np.median(self.X_train))
        print("Isolation Forest trained successfully.")

    def evaluate_transaction(self, amount: float, recent_txs: List) -> tuple[bool, float]:
        """
        Evaluate single transaction against rules and ML model.
        Returns:
            (is_fraud: bool, anomaly_score: float)
        """
        # Rule 1: High Transaction Amount Override. Checked before the model, which
        # can't score amounts beyond float32 range.
        if amount > 10000:
            return True, 1.0

        # ML Anomaly Score. score_samples is the negated anomaly score of Liu et al.
        # (2008), so anomaly_score is in (0, 1], higher = more unusual. With this
        # baseline, typical amounts score about 0.45-0.58 and the model's scores
        # level off near 0.79; 0.95 and 1.0 come only from the rules.
        raw = self.model.score_samples(np.array([[amount]]))[0]
        anomaly_score = float(-raw)

        # The model's own threshold (offset_, set by contamination=0.05), applied
        # only above the median. Clipping the baseline at $5 leaves $6-$18 sparse, so
        # the model also isolates small everyday payments; this flag is for unusually
        # large ones. In practice amounts above about $338 are flagged.
        is_fraud = bool(raw < self.model.offset_ and amount > self.median_amount)

        # Rule 2: Velocity Check (e.g., >3 transactions in last 60 seconds)
        # recent_txs comes sorted descending by timestamp
        if len(recent_txs) >= 3:
            now = datetime.now(timezone.utc)
            # count how many happened in the last 60 seconds
            rapid_txs = [tx for tx in recent_txs if (now - tx.timestamp).total_seconds() < 60]
            if len(rapid_txs) >= 3:
                is_fraud = True
                anomaly_score = max(anomaly_score, 0.95)

        return is_fraud, round(anomaly_score, 4)

# Global singleton
fraud_engine = FraudDetectionService()
