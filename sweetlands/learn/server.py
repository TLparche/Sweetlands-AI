import multiprocessing as mp
import subprocess
import threading
from collections import deque
from multiprocessing.connection import wait
from time import perf_counter

from .rollout import worker


class Rollouts:
    def __init__(self, directory, workers):
        self.pipes = []
        self.processes = []
        ctx = mp.get_context("spawn")
        for _ in range(workers):
            parent, child = ctx.Pipe()
            process = ctx.Process(target=worker, args=(child, directory))
            process.start()
            child.close()
            self.pipes.append(parent)
            self.processes.append(process)

    def collect(self, jobs, model=None):
        pending = deque(enumerate(jobs))
        active, completed = {}, {}
        forward_rows = calls = 0
        infer_seconds = 0.0

        def dispatch(pipe):
            if pending:
                i, job = pending.popleft()
                pipe.send(job)
                active[pipe] = i

        for pipe in self.pipes:
            dispatch(pipe)
        while active:
            messages = []
            for pipe in wait(active):
                kind, payload = pipe.recv()
                if kind == "infer":
                    messages.append((pipe, payload))
                elif kind == "episode":
                    completed[active.pop(pipe)] = payload
                    dispatch(pipe)
                else:
                    raise RuntimeError(payload)
            if messages:
                start = perf_counter()
                rows = [row for _, group in messages for row in group]
                predictions = iter(model.predict(rows))
                for pipe, group in messages:
                    pipe.send([next(predictions) for _ in group])
                calls += 1
                forward_rows += len(rows)
                infer_seconds += perf_counter() - start
        return [completed[i] for i in sorted(completed)], {
            "forward_batches": calls,
            "forward_rows": forward_rows,
            "inference_service_seconds": infer_seconds,
        }

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *args):
        for pipe, process in zip(self.pipes, self.processes, strict=True):
            if exc_type is None and process.is_alive():
                pipe.send(None)
            elif process.is_alive():
                process.terminate()
            pipe.close()
        for process in self.processes:
            process.join()


class DeviceMonitor:
    def __init__(self):
        self.samples = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self.stop.is_set():
            try:
                result = subprocess.run(
                    [
                        "nvidia-smi",
                        "-i",
                        "0",
                        "--query-gpu=utilization.gpu,memory.used",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                util, memory = map(int, result.stdout.strip().split(","))
                self.samples.append((util, memory))
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            self.stop.wait(1.0)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()
