import unittest
from types import SimpleNamespace

from app.main import (
    GameReanalysisRequest,
    enqueue_failed_analysis_games,
)


class FakeQuery:
    def __init__(self, items):
        self.items = list(items)

    def filter(self, condition):
        column = getattr(condition, "left", None)
        value = getattr(getattr(condition, "right", None), "value", None)
        key = getattr(column, "key", None)
        if key is not None:
            self.items = [
                item for item in self.items
                if getattr(item, key) == value
            ]
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def with_for_update(self, **_kwargs):
        return self

    def all(self):
        return self.items

    def count(self):
        return len(self.items)

    def first(self):
        return self.items[0] if self.items else None


class FakeDatabase:
    def __init__(self, games):
        self.games = games
        self.commits = 0

    def query(self, _model):
        return FakeQuery(self.games)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


class FakeQueue:
    def __init__(self, failing_game_ids=None):
        self.failing_game_ids = set(failing_game_ids or [])
        self.jobs = []

    def fetch_job(self, _job_id):
        return None

    def enqueue(self, _function, game_id, *args, **kwargs):
        if game_id in self.failing_game_ids:
            raise RuntimeError("Redis test failure")
        self.jobs.append((game_id, args, kwargs))
        return SimpleNamespace(id=kwargs["job_id"])


def make_game(game_id, status):
    return SimpleNamespace(
        id=game_id,
        status=status,
        progress_plies=8,
        analysis_error="previous error" if status == "failed" else None,
        analysis_job_id=f"old-job-{game_id}",
    )


class FailedAnalysisRetryTests(unittest.TestCase):
    def test_bulk_retry_only_requeues_failed_games(self):
        failed_one = make_game(1, "failed")
        queued = make_game(2, "queued")
        completed = make_game(3, "completed")
        failed_two = make_game(4, "failed")
        db = FakeDatabase([failed_one, queued, completed, failed_two])
        queue = FakeQueue()

        result = enqueue_failed_analysis_games(
            db,
            queue,
            GameReanalysisRequest(
                limit_mode="depth",
                depth=22,
                multipv=2,
            ),
        )

        self.assertEqual(result["queued_count"], 2)
        self.assertEqual(result["game_ids"], [1, 4])
        self.assertEqual(result["failed_count"], 0)
        self.assertEqual([job[0] for job in queue.jobs], [1, 4])
        self.assertTrue(all(job[2]["job_timeout"] == 3600 for job in queue.jobs))
        self.assertTrue(all(job[1][0] == "depth" for job in queue.jobs))
        self.assertTrue(all(job[1][2] == 22 for job in queue.jobs))
        self.assertEqual(failed_one.status, "queued")
        self.assertEqual(failed_two.status, "queued")
        self.assertEqual(failed_one.progress_plies, 0)
        self.assertIsNone(failed_one.analysis_error)
        self.assertEqual(queued.status, "queued")
        self.assertEqual(completed.status, "completed")

    def test_failed_enqueue_restores_failed_status_and_error(self):
        failed = make_game(9, "failed")
        db = FakeDatabase([failed])
        queue = FakeQueue(failing_game_ids={9})

        result = enqueue_failed_analysis_games(
            db,
            queue,
            GameReanalysisRequest(),
        )

        self.assertEqual(result["queued_count"], 0)
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(failed.status, "failed")
        self.assertIn("Redis test failure", failed.analysis_error)
        self.assertEqual(result["errors"][0]["game_id"], 9)

    def test_no_failed_games_returns_without_enqueueing(self):
        queued = make_game(5, "queued")
        completed = make_game(6, "completed")
        db = FakeDatabase([queued, completed])
        queue = FakeQueue()

        result = enqueue_failed_analysis_games(
            db,
            queue,
            GameReanalysisRequest(),
        )

        self.assertEqual(result["queued_count"], 0)
        self.assertEqual(result["failed_count"], 0)
        self.assertEqual(queue.jobs, [])
        self.assertEqual(result["game_ids"], [])


if __name__ == "__main__":
    unittest.main()
