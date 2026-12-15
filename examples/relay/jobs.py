"""Redis carries Celery messages and holds the generated sheet for ten minutes."""

import os
from datetime import UTC, datetime

from celery import Celery
from store import tickets

namespace = os.environ["RELAY_NAMESPACE"]
url = os.environ["RELAY_REDIS"]
app = Celery("relay", broker=url + "/0", backend=url + "/1")
app.conf.update(
    # This foreground worker has no use for Celery's broadcast control channel.
    worker_enable_remote_control=False,
    task_default_queue=namespace,
    broker_transport_options={"global_keyprefix": f"{namespace}:"},
    result_backend_transport_options={"global_keyprefix": f"{namespace}:"},
    result_expires=600,
)


@app.task
def handoff():
    queue = [row for row in tickets() if not row["resolved"]]
    return {
        "created": datetime.now(UTC).isoformat(),
        "urgent": sum(row["urgent"] for row in queue),
        "open": len(queue),
        "lines": [
            f"#{row['id']} · {row['customer']}: {row['subject']}" for row in queue
        ],
    }
