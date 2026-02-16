"""
Sync Stripe subscription status to Postgres.
Production-oriented: batched processing, per-batch commit, Stripe retries,
advisory lock, timeouts, exit codes, redacted logging.

Required env: STRIPE_API_KEY.
Optional env: DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT,
  DB_CONNECT_TIMEOUT_SEC, DB_STATEMENT_TIMEOUT_MS, PGSSLMODE,
  SYNC_BATCH_SIZE, STRIPE_ERROR_EXIT_THRESHOLD, STRIPE_MAX_RETRIES, STRIPE_RETRY_BASE_SEC.
"""

from __future__ import annotations

import logging
import os
import sys
import time
import uuid

import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
import stripe

load_dotenv()

# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# Lock id for "single sync job at a time" (must fit PostgreSQL bigint: ±2^63-1)
ADVISORY_LOCK_ID = 0x73747269  # 1936284393


def _redact_email(email: str) -> str:
    """Redact email for logs: a***@domain.com."""
    if not email or "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


# -----------------------------------------------------------------------------
# Config
# -----------------------------------------------------------------------------

def _get_required_env(name: str) -> str:
    value = os.getenv(name)
    if not value or not value.strip():
        raise SystemExit(f"Missing or empty required env: {name}")
    return value.strip()


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_config() -> dict:
    """Load and validate config from environment. Exits on missing required vars."""
    db = {
        "dbname": os.getenv("DB_NAME", "user_data"),
        "user": os.getenv("DB_USER", "admin"),
        "password": os.getenv("DB_PASSWORD", ""),
        "host": os.getenv("DB_HOST", "localhost"),
        "port": os.getenv("DB_PORT", "5432"),
    }
    connect_timeout = _int_env("DB_CONNECT_TIMEOUT_SEC", 10)
    statement_timeout_ms = _int_env("DB_STATEMENT_TIMEOUT_MS", 300_000)  # 5 min per batch
    if connect_timeout > 0:
        db["connect_timeout"] = connect_timeout
    options = []
    if statement_timeout_ms > 0:
        options.append(f"-c statement_timeout={statement_timeout_ms}")
    if options:
        db["options"] = " ".join(options)
    sslmode = os.getenv("PGSSLMODE", "").strip()
    if sslmode:
        db["sslmode"] = sslmode

    return {
        "stripe_api_key": _get_required_env("STRIPE_API_KEY"),
        "db": db,
        "batch_size": _int_env("SYNC_BATCH_SIZE", 5000),
        "stripe_error_exit_threshold": _int_env("STRIPE_ERROR_EXIT_THRESHOLD", 0),  # 0 = exit 1 if any error
        "stripe_max_retries": _int_env("STRIPE_MAX_RETRIES", 3),
        "stripe_retry_base_sec": _int_env("STRIPE_RETRY_BASE_SEC", 1),
    }


# -----------------------------------------------------------------------------
# Database
# -----------------------------------------------------------------------------

def get_db_connection(config: dict):
    """Return a connection using config. Caller must use as context manager or close."""
    return psycopg2.connect(**config["db"])


def fetch_user_email_batches(config: dict, batch_size: int):
    """
    Yield batches of user emails from the DB. Cursor-based (email > last),
    so memory stays bounded regardless of table size.
    """
    with get_db_connection(config) as conn:
        with conn.cursor() as cur:
            last = ""
            while True:
                cur.execute(
                    "SELECT email FROM users WHERE email > %s ORDER BY email LIMIT %s",
                    (last, batch_size),
                )
                rows = cur.fetchall()
                if not rows:
                    break
                batch = [r[0] for r in rows]
                yield batch
                last = batch[-1]


def try_advisory_lock(conn, lock_id: int = ADVISORY_LOCK_ID) -> bool:
    """Acquire advisory lock if available. Returns True if acquired."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (lock_id,))
        return cur.fetchone()[0]


def release_advisory_lock(conn, lock_id: int = ADVISORY_LOCK_ID) -> None:
    """Release advisory lock. Rolls back any aborted transaction first so unlock can run."""
    try:
        conn.rollback()
    except Exception:
        pass
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s)", (lock_id,))


# -----------------------------------------------------------------------------
# Stripe: retries and subscription logic
# -----------------------------------------------------------------------------

ACTIVE_SUBSCRIPTION_STATUSES = ("active", "trialing")

# HTTP status codes we retry (transient)
STRIPE_RETRY_STATUSES = (429, 500, 502, 503, 504)


def _is_retryable_stripe_error(e: stripe.StripeError) -> bool:
    if hasattr(e, "http_status") and e.http_status in STRIPE_RETRY_STATUSES:
        return True
    # Network/timeout-style errors
    if "timeout" in str(e).lower() or "connection" in str(e).lower():
        return True
    return False


def _stripe_call_with_retry(callable_fn, max_retries: int, base_delay_sec: float):
    """Run callable_fn(); retry on retryable StripeError with exponential backoff."""
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            return callable_fn()
        except stripe.StripeError as e:
            last_err = e
            if attempt == max_retries or not _is_retryable_stripe_error(e):
                raise
            delay = base_delay_sec * (2 ** attempt)
            logger.debug(
                "Stripe retry in %.1fs (attempt %d): %s",
                delay,
                attempt + 1,
                str(e)[:100],
            )
            time.sleep(delay)
    raise last_err


def _customer_has_active_or_trialing_subscription(
    customer_id: str,
    config: dict,
) -> bool:
    """
    True if the customer has ANY subscription with status in ACTIVE_SUBSCRIPTION_STATUSES.
    Uses Stripe auto_paging_iter(); does not assume order. Retries on 429/5xx.
    """
    def _call():
        for sub in stripe.Subscription.list(
            customer=customer_id, status="all"
        ).auto_paging_iter():
            if sub.status in ACTIVE_SUBSCRIPTION_STATUSES:
                return True
        return False

    return _stripe_call_with_retry(
        _call,
        config["stripe_max_retries"],
        config["stripe_retry_base_sec"],
    )


def _resolve_status_for_email(email: str, config: dict, run_id: str) -> str:
    """
    Resolve sub_status for one email using Stripe. Returns 'active' or 'inactive'.
    Logs missing customer with redacted email. Raises stripe.StripeError after retries.
    """
    def _list_customers():
        return stripe.Customer.list(email=email, limit=1)

    customers = _stripe_call_with_retry(
        _list_customers,
        config["stripe_max_retries"],
        config["stripe_retry_base_sec"],
    )
    if not customers.data:
        logger.info(
            "run_id=%s No Stripe customer for %s, setting inactive",
            run_id[:8],
            _redact_email(email),
        )
        return "inactive"
    customer = customers.data[0]
    return (
        "active"
        if _customer_has_active_or_trialing_subscription(customer.id, config)
        else "inactive"
    )


# -----------------------------------------------------------------------------
# Sync (one batch = one transaction)
# -----------------------------------------------------------------------------

def _sync_one_batch(
    emails: list[str],
    config: dict,
    run_id: str,
) -> tuple[int, int, int]:
    """
    Process one batch in a single transaction. Returns (updated, stripe_errors, no_row).
    """
    updated = 0
    stripe_errors = 0
    no_row = 0

    with get_db_connection(config) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            for email in emails:
                try:
                    status = _resolve_status_for_email(email, config, run_id)
                    cur.execute(
                        "UPDATE users SET sub_status = %s WHERE email = %s",
                        (status, email),
                    )
                    if cur.rowcount == 0:
                        no_row += 1
                        logger.warning(
                            "run_id=%s UPDATE matched 0 rows for %s",
                            run_id[:8],
                            _redact_email(email),
                        )
                    else:
                        updated += 1
                except stripe.StripeError as e:
                    stripe_errors += 1
                    logger.warning(
                        "run_id=%s Stripe error for %s: %s (skipped)",
                        run_id[:8],
                        _redact_email(email),
                        str(e)[:80],
                        exc_info=False,
                    )
                except Exception:
                    logger.exception("run_id=%s Unexpected error", run_id[:8])
                    raise
            conn.commit()

    return updated, stripe_errors, no_row


def run_sync(config: dict) -> tuple[int, int, int, int]:
    """
    Run full sync: acquire advisory lock, process batches, release lock.
    Returns (total_updated, total_stripe_errors, total_no_row, batches_done).
    Exits with 1 if lock cannot be acquired; does not exit on Stripe errors
    (caller should check return and exit based on threshold).
    """
    run_id = str(uuid.uuid4())
    batch_size = config["batch_size"]
    total_updated = 0
    total_stripe_errors = 0
    total_no_row = 0
    batches_done = 0

    # Hold one connection for the lock for the entire run (lock is per-session)
    lock_conn = get_db_connection(config)
    try:
        if not try_advisory_lock(lock_conn, ADVISORY_LOCK_ID):
            logger.error("Another sync is already running (advisory lock held). Exiting.")
            sys.exit(1)
        lock_conn.commit()

        logger.info("run_id=%s Starting sync (batch_size=%d)", run_id[:8], batch_size)

        for batch in fetch_user_email_batches(config, batch_size):
            u, se, nr = _sync_one_batch(batch, config, run_id)
            total_updated += u
            total_stripe_errors += se
            total_no_row += nr
            batches_done += 1
            logger.info(
                "run_id=%s Batch done. updated=%d stripe_errors=%d no_row=%d (total batches=%d)",
                run_id[:8],
                u,
                se,
                nr,
                batches_done,
            )
    finally:
        release_advisory_lock(lock_conn, ADVISORY_LOCK_ID)
        lock_conn.close()
        logger.info("run_id=%s Lock released.", run_id[:8])

    logger.info(
        "run_id=%s Sync completed. updated=%d stripe_errors=%d no_row=%d batches=%d",
        run_id[:8],
        total_updated,
        total_stripe_errors,
        total_no_row,
        batches_done,
    )
    return total_updated, total_stripe_errors, total_no_row, batches_done


# -----------------------------------------------------------------------------
# Entrypoint
# -----------------------------------------------------------------------------

def main() -> None:
    config = load_config()
    stripe.api_key = config["stripe_api_key"]

    updated, stripe_errors, no_row, batches = run_sync(config)

    if batches == 0:
        logger.info("No users to sync.")
        return

    threshold = config["stripe_error_exit_threshold"]
    if stripe_errors > threshold:
        logger.error(
            "Stripe errors %d exceed threshold %d. Exiting with code 1.",
            stripe_errors,
            threshold,
        )
        sys.exit(1)

    logger.info("Sync finished successfully.")


if __name__ == "__main__":
    main()
