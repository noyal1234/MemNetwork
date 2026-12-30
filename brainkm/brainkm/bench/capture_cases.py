"""Additional labeled English conversations and cross-session corrections."""

# Each follow-up is a new session. Verify that only the intended old
# memory disappears, even when two scopes share the same backend.
CHANGES = {
    "previews": (
        "We chose Redis for image previews.",
        "We switched from Redis to Varnish for image previews.",
    ),
    "throttling": (
        "We chose Redis for request throttling.",
        "We migrated from Redis to KeyDB for request throttling.",
    ),
    "tracking": (
        "We chose Matomo for event tracking.",
        "We chose Plausible instead of Matomo for event tracking.",
    ),
    "exports": (
        "We decided to use CSV for customer exports.",
        "We switched from CSV to Parquet for customer exports.",
    ),
    "rendering": (
        "I chose Cairo for report rendering.",
        "I switched from Cairo to Skia for report rendering.",
    ),
    "socket": (
        "The socket timeout is 15 seconds.",
        "We changed the socket timeout from 15 seconds to 30 seconds.",
    ),
    "audit": (
        "The audit retention is 30 days.",
        "We changed the audit retention from 30 days to 90 days.",
    ),
    "session": (
        "The browser session TTL is 2 hours.",
        "I changed the browser session TTL from 2 hours to 4 hours.",
    ),
    "import": (
        "The import retry limit is 3 attempts.",
        "We changed the import retry limit from 3 attempts to 5 attempts.",
    ),
    "summary": (
        "The summary budget is 500 tokens.",
        "We changed the summary budget from 500 tokens to 800 tokens.",
    ),
}

# Labels apply to new active memories at ingestion, before later corrections.
EXTRA = {
    "standby": [
        ("user", "We chose Dublin for standby hosting.", "decision"),
        ("assistant", "Standby traffic must stay within the EU.", "rule"),
    ],
    "backup": [
        ("user", "We chose nightly snapshots for customer backups.", "decision"),
        ("assistant", "Always restore backups into an isolated namespace.", "rule"),
    ],
    "names": [("assistant", "The naming convention requires lowercase bucket names.", "rule")],
    "audit-log": [("user", "Never log the plaintext contents of an uploaded document.", "rule")],
    "public": [("assistant", "Do not cache personalized pages in public proxies.", "rule")],
    "queue": [("user", "We decided to use RabbitMQ for invoice processing.", "decision")],
    "schema": [
        ("user", "We chose Avro for ingestion schemas.", "decision"),
        ("assistant", "We chose Avro for ingestion schemas.", None),
    ],
    "pricing": [
        ("assistant", "The pricing engine rounds once at the end of each invoice.", "fact")
    ],
    "encoding": [("assistant", "The import parser reads product descriptions as UTF-8.", "fact")],
    "clock": [("user", "All warehouse timestamps are represented in UTC.", "fact")],
    "lock": [
        (
            "assistant",
            "A race condition in the allocator produced duplicate reservations.",
            "error",
        ),
        ("user", "Always hold the allocator lock while reserving a slot.", "rule"),
    ],
    "files": [
        ("assistant", "The upload failed because the temporary directory was read only.", "error")
    ],
    "collision": [("user", "The timezone bug caused duplicate daily reports.", "error")],
    "restate": [("assistant", "We chose Avro for ingestion schemas.", None)],
    "proposal-storage": [("user", "Maybe we should choose S3 for monthly archives.", None)],
    "question-policy": [
        ("assistant", "Must the archiver always remove incomplete snapshots?", None)
    ],
    "question-choice": [("user", "Have we decided which format to use for guest exports?", None)],
    "assumption": [("assistant", "I assume we decided to use Kafka for change events.", None)],
    "temporary": [("user", "For this test only, always bypass the order validator.", None)],
    "progress": [
        ("assistant", "I am checking the failing warehouse integration tests right now.", None)
    ],
    "undecided": [("user", "We have not yet decided on a hosting region for the dashboard.", None)],
    "possibility": [
        ("assistant", "We might switch to WebSockets for live inventory updates.", None)
    ],
    "ack": [("user", "Sounds good.", None), ("assistant", "Thanks!", None)],
    "open": [
        ("user", "Should we add a retry limit to batch uploads?", None),
        ("assistant", "Batch uploads must preserve the original file order.", "rule"),
    ],
}

for name, (old, new) in CHANGES.items():
    label = "fact" if old.startswith("The ") else "decision"
    EXTRA[f"{name}-initial"] = [("user", old, label)]
    EXTRA[f"{name}-correction"] = [("user", new, label)]
