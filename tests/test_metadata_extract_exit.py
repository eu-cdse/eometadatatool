import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_SCRIPT = textwrap.dedent(
    '''
    import asyncio
    import multiprocessing
    import sys
    import threading
    from pathlib import Path
    from unittest.mock import patch

    from eometadatatool import metadata_extract as module
    from eometadatatool.errors import NoTemplateError

    def report_error(**kwargs):
        if kwargs['worker_id'] == 0:
            tasks = kwargs['tasks']
            task = tasks.get()
            kwargs['results'].put(module._ResultItem(task.scene, None, NoTemplateError('fixture')))
        # Keep both workers alive until the parent cleans them up.
        threading.Event().wait()

    def reject_start(process):
        raise PermissionError('fixture')

    if __name__ == '__main__':
        start_failure = sys.argv[1] == 'startup'
        expected_error = (
            PermissionError('fixture') if start_failure else NoTemplateError('fixture')
        )
        patches = (
            patch.object(module.Process, 'start', reject_start)
            if start_failure
            else patch.object(module, '_run_cpu_worker_sync', report_error)
        )
        # Fill the task pipe so the feeder cannot flush it after either failure.
        scenes = [Path(f'/nonexistent/scene-{i}') for i in range(20000)]
        with patches:
            try:
                asyncio.run(
                    module.extract_metadata(
                        scene=scenes,
                        fail_log='raise',
                        num_workers=2,
                        concurrency_per_worker=4,
                        task_timeout=60,
                        out_pattern='/nonexistent/{name}',
                    )
                )
            except type(expected_error) as error:
                assert str(error) == str(expected_error)
            else:
                raise AssertionError('Expected extraction to fail')
        assert not multiprocessing.active_children()
        assert not any(t.name == 'QueueFeederThread' for t in threading.enumerate())
    '''
)


@pytest.mark.parametrize('failure', ['startup', 'result'])
def test_failing_batch_releases_workers_and_queues(tmp_path: Path, failure: str):
    script = tmp_path / 'check_batch_exit.py'
    script.write_text(_SCRIPT)
    proc = subprocess.run(
        [sys.executable, str(script), failure],
        capture_output=True,
        text=True,
        # spawned workers import the package: slow while the rest of the suite runs
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
