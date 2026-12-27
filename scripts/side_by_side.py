"""Do the same work for several servers or files at the same time, each on a processor of its own."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_all_start_methods, get_context
import os
from typing import Any, Callable, Sequence


def side_by_side(work: Callable[[Any], Any], parts: Sequence[Any], *, worth_it: bool = True) -> list[Any]:
    """``[work(part) for part in parts]``, in less time where the work is ``worth_it``.

    ``work`` only reads: what it changes is lost with its process. A part that fails is done once more here, so its error
    is the one it would have been and names the place where the work stopped.
    """
    processes = min(len(parts), os.cpu_count() or 1)
    if not worth_it or processes < 2 or "fork" not in get_all_start_methods():
        return [work(part) for part in parts]
    with ProcessPoolExecutor(processes, mp_context=get_context("fork")) as pool:
        waiting = [pool.submit(work, part) for part in parts]
        answers = [answer.result() if answer.exception() is None else None for answer in waiting]
        failed = [place for place, answer in enumerate(waiting) if answer.exception() is not None]
    for place in failed:
        answers[place] = work(parts[place])
    return answers
