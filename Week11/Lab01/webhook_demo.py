"""
Lab 02 Demo: Payment Webhook Sender (Retry + Exponential Backoff + HMAC)
& Merchant Receiver (HMAC Verification + Event Deduplication).

Chạy trực tiếp: python webhook_demo.py
"""

import hashlib
import hmac
import json
import random
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request

WEBHOOK_SECRET = "whsec_live_9f8e7d6c5b4a3f2e1d0c"
DB_PATH = ":memory:"

# Shared in-memory SQLite connection for demo persistence across requests
db_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
db_lock = threading.Lock()

with db_lock:
    db_conn.execute(
        """
        CREATE TABLE processed_events (
            event_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            processed_at TEXT NOT NULL
        )
        """
    )
    db_conn.execute(
        """
        CREATE TABLE merchant_ledger (
            payment_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            amount INTEGER NOT NULL,
            status TEXT NOT NULL
        )
        """
    )
    db_conn.commit()

app = Flask(__name__)

# Simulate transient failure on first attempt (e.g., 503 Service Unavailable)
attempt_tracker = {"count": 0}


def compute_signature(secret: str, timestamp: str, raw_body: bytes) -> str:
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


@app.post("/webhooks/payment")
def merchant_webhook_receiver():
    # 1. Verify headers & timestamp tolerance (5 minutes)
    timestamp = request.headers.get("X-Webhook-Timestamp", "")
    signature_header = request.headers.get("X-Webhook-Signature", "")
    raw_body = request.get_data()

    if not timestamp or not signature_header:
        return jsonify({"error": "Missing authentication headers"}), 401

    try:
        ts_int = int(timestamp)
    except ValueError:
        return jsonify({"error": "Invalid timestamp"}), 401

    if abs(int(time.time()) - ts_int) > 300:
        return jsonify({"error": "Timestamp outside tolerance window"}), 401

    # Parse v1 signature
    parts = dict(item.split("=", 1) for item in signature_header.split(",") if "=" in item)
    provided_sig = parts.get("v1", "")
    expected_sig = compute_signature(WEBHOOK_SECRET, timestamp, raw_body)

    if not hmac.compare_digest(provided_sig, expected_sig):
        return jsonify({"error": "Invalid HMAC signature"}), 401

    # Simulate server crash/503 on the very first delivery attempt
    attempt_tracker["count"] += 1
    if attempt_tracker["count"] == 1:
        print("[Receiver] Simulated 503 Service Unavailable on attempt #1")
        return jsonify({"error": "Temporary maintenance"}), 503

    payload = json.loads(raw_body.decode("utf-8"))
    event_id = payload["event_id"]
    event_type = payload["event_type"]
    data = payload["data"]

    # 2. Atomic Deduplication + Business Logic
    with db_lock:
        cursor = db_conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                "INSERT INTO processed_events (event_id, event_type, processed_at) VALUES (?, ?, ?)",
                (event_id, event_type, datetime.now(timezone.utc).isoformat()),
            )
            if event_type == "payment.paid":
                cursor.execute(
                    "INSERT INTO merchant_ledger (payment_id, order_id, amount, status) VALUES (?, ?, ?, ?)",
                    (data["payment_id"], data["order_id"], data["amount"], "paid"),
                )
            db_conn.commit()
            print(f"[Receiver] Processed NEW event {event_id}: credited {data['amount']} {data['currency']}")
            return jsonify({"status": "processed", "event_id": event_id}), 200
        except sqlite3.IntegrityError:
            db_conn.rollback()
            print(f"[Receiver] Duplicate event {event_id} ignored safely (200 OK)")
            return jsonify({"status": "already_processed", "event_id": event_id}), 200


def send_webhook_with_retry(target_url: str, event_payload: dict, max_retries: int = 4) -> None:
    raw_body = json.dumps(event_payload).encode("utf-8")
    base_delay = 0.5  # seconds (shortened for local demo)

    for attempt in range(1, max_retries + 1):
        timestamp = str(int(time.time()))
        sig = compute_signature(WEBHOOK_SECRET, timestamp, raw_body)
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Id": event_payload["event_id"],
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": f"t={timestamp},v1={sig}",
        }
        try:
            print(f"[Sender] Delivering event {event_payload['event_id']} (attempt #{attempt})...")
            resp = requests.post(target_url, data=raw_body, headers=headers, timeout=3)
            if 200 <= resp.status_code < 300:
                print(f"[Sender] Delivery succeeded on attempt #{attempt}: {resp.json()}")
                return
            if resp.status_code in {408, 429, 500, 502, 503, 504}:
                raise RuntimeError(f"Retryable HTTP status: {resp.status_code}")
            print(f"[Sender] Non-retryable error {resp.status_code}. Aborting.")
            return
        except Exception as exc:
            if attempt == max_retries:
                print(f"[Sender] Max retries reached. Moving {event_payload['event_id']} to DLQ.")
                return
            backoff = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.2)
            print(f"[Sender] Attempt #{attempt} failed ({exc}). Retrying in {backoff:.2f}s...")
            time.sleep(backoff)


def run_server():
    app.run(host="127.0.0.1", port=5055, debug=False, use_reloader=False)


if __name__ == "__main__":
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    time.sleep(0.8)

    payment_event = {
        "event_id": f"evt_{uuid.uuid4().hex[:16]}",
        "event_type": "payment.paid",
        "api_version": "2026-12-01",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data": {
            "payment_id": "pay_8f2a9c10",
            "order_id": "ord_20261208_0091",
            "merchant_id": "mer_vn_42",
            "amount": 500000,
            "currency": "VND",
            "status": "paid",
            "paid_at": datetime.now(timezone.utc).isoformat(),
        },
    }

    url = "http://127.0.0.1:5055/webhooks/payment"
    # Delivery 1: Attempt #1 fails with 503, Attempt #2 succeeds
    send_webhook_with_retry(url, payment_event)

    # Simulate network duplicate redelivery of the exact same event_id
    print("\n--- Simulating duplicate delivery of the same event ---")
    send_webhook_with_retry(url, payment_event)

    with db_lock:
        rows = db_conn.execute("SELECT * FROM merchant_ledger").fetchall()
        print(f"\n[Audit] Final merchant_ledger rows (must be 1): {rows}")
