from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from site_capture.execution import BatchControl, Stage2Summary
from site_capture.gui.worker import BatchWorker
from site_capture.models import RunConfig
from site_capture.persistence import JobRepository


class ResumeRepositoryTests(unittest.TestCase):
    def test_decline_resume_cancels_unfinished_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = JobRepository(Path(directory) / "jobs.db")
            run_id = repository.create_run(
                RunConfig(
                    keywords=("keyword",),
                    domains=("example.com",),
                    output_root=Path(directory) / "output",
                    profile_dir=Path(directory) / "profile",
                )
            )

            repository.decline_resume(run_id)

            self.assertIsNone(repository.latest_resumable_run_id())
            self.assertEqual(
                [row[1] for row in repository.job_display_rows(run_id)],
                ["cancelled"],
            )


class WorkerRecoveryTests(unittest.TestCase):
    def test_worker_does_not_recover_runs_while_another_worker_may_be_active(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = RunConfig(
                keywords=("keyword",),
                domains=("example.com",),
                output_root=Path(directory) / "output",
                profile_dir=Path(directory) / "profile",
            )
            repository = MagicMock()
            repository.create_run.return_value = "run-id"
            runner = MagicMock()
            runner.run.return_value = Stage2Summary(total=1)

            with patch(
                "site_capture.gui.worker.application_data_directory",
                return_value=Path(directory),
            ), patch(
                "site_capture.gui.worker.JobRepository",
                return_value=repository,
            ), patch(
                "site_capture.gui.worker.Stage2Runner",
                return_value=runner,
            ):
                BatchWorker(config, BatchControl()).run()

            repository.recover_interrupted_runs.assert_not_called()
