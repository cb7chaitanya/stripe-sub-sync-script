#!/usr/bin/env python3
"""Insert or ensure users exist in the DB. Add emails that exist as Stripe customers."""
import os
import sys
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def seed_users(emails):
    if not emails:
        print("Usage: python seed_users.py email1@example.com email2@example.com ...")
        sys.exit(1)
    conn = psycopg2.connect(
        dbname=os.getenv("DB_NAME", "user_data"),
        user=os.getenv("DB_USER", "admin"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
    )
    cur = conn.cursor()
    for email in emails:
        cur.execute(
            "INSERT INTO users (email, sub_status) VALUES (%s, 'inactive') ON CONFLICT (email) DO NOTHING",
            (email.strip(),),
        )
    conn.commit()
    cur.close()
    conn.close()
    print(f"Seeded {len(emails)} user(s). Run sync_subscriptions.py to sync from Stripe.")

if __name__ == "__main__":
    seed_users(sys.argv[1:])
