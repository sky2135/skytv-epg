"""Do the same work for several servers or files at the same time, each on a processor of its own."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_all_start_methods, get_context
import os
from typing import Any, Callable, Sequence

MANY_CHANNELS = 1_000  # are worth the start of other processes
_given: tuple[Callable[[Any], Any], Sequence[Any]] = (repr, ())  # to this process


def _start(work: Callable[[Any], Any], parts: Sequence[Any]) -> None:
    global _given
    _given = work, parts


def _do(place: int) -> Any:
    work, parts = _given
    return work(parts[place])


def side_by_side(work: Callable[[Any], Any], parts: Sequence[Any], *, worth_it: bool = True) -> list[Any]:
    """``[work(part) for part in parts]``, in less time where the work is ``worth_it``.

    ``work`` only reads: what it changes is lost with its process. A part that fails is done once more here, so its error
    is the one it would have been and names the place where the work stopped. The processes find ``work`` and ``parts`` in
    the memory as they are, large or not; only the answers are sent.
    """
    processes = min(len(parts), os.cpu_count() or 1)
    if not worth_it or processes < 2 or "fork" not in get_all_start_methods():
        return [work(part) for part in parts]
    with ProcessPoolExecutor(processes, mp_context=get_context("fork"), initializer=_start, initargs=(work, parts)) as pool:
        waiting = [pool.submit(_do, place) for place in range(len(parts))]
        answers = [answer.result() if answer.exception() is None else None for answer in waiting]
        failed = [place for place, answer in enumerate(waiting) if answer.exception() is not None]
    for place in failed:
        answers[place] = work(parts[place])
    return answers


def for_each(work: Callable[[Any], Any], items: Sequence[Any], *, together: int = 500) -> list[Any]:
    """``[work(item) for item in items]``, many of them ``together`` in a process. For few it starts none."""
    def piece(start: int) -> list[Any]:
        return [work(item) for item in items[start:start + together]]

    return [answer for answers in side_by_side(piece, range(0, len(items), together)) for answer in answers]
