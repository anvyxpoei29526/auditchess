import os

from redis import Redis
from rq import Queue, Worker


def main():
    connection = Redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0")
    )

    queue = Queue("analysis", connection=connection)

    worker = Worker(
        [queue],
        connection=connection,
    )

    print("AuditChess Analysis Worker gestartet.")
    worker.work()


if __name__ == "__main__":
    main()
