"""Reconnect transport failures without discarding or rewriting stored evidence."""
from threading import Lock

from .adapters import FrameError

# A short pause before restarting an input stream that aborted on one bad frame.
FRAME_RESTART_SECONDS = 1
# Repeated unreadable frames with no good scan usually mean a wrong baud rate or
# profile; report the reader as 'error' in heartbeats so the club can see it.
DISCARDS_BEFORE_ERROR = 5


class ReaderStatus:
    def __init__(self):
        self._lock = Lock()
        self._state = 'not_probed'
        self._discarded = 0
        self._consecutive_discards = 0

    def set(self, value):
        if value not in ('not_probed', 'waiting', 'error'):
            raise ValueError('Unknown reader state')
        with self._lock:
            self._state = value

    def record_scan(self):
        with self._lock:
            self._state = 'waiting'
            self._consecutive_discards = 0

    def record_discard(self):
        with self._lock:
            self._discarded += 1
            self._consecutive_discards += 1
            if self._consecutive_discards >= DISCARDS_BEFORE_ERROR:
                self._state = 'error'

    def snapshot(self):
        with self._lock:
            return self._state

    def discarded(self):
        with self._lock:
            return self._discarded


def capture(factory, queue, config, stop, status, *, reconnect=True, notify=print):
    delay = 5
    while not stop.is_set():
        readings = None
        restart_after = None
        try:
            readings = factory().readings()
            for reading in readings:
                if stop.is_set():
                    return
                try:
                    queue.enqueue(config, reading)
                except FrameError:
                    # Never echo the tag: it may identify a private ring.
                    status.record_discard()
                    notify('Unreadable scan discarded. Check the reader format if this repeats.')
                    continue
                status.record_scan()
                delay = 5
                notify('Scan queued locally.')
            if not reconnect:
                return  # Console EOF must not become a reconnect hot loop.
            raise OSError('Reader stream ended')
        except (FrameError, UnicodeDecodeError):
            # The adapter's stream stopped on a bad frame; restart it and keep capturing.
            status.record_discard()
            notify('Unreadable scan discarded. Restarting reader input.')
            restart_after = FRAME_RESTART_SECONDS
        except OSError:
            status.set('error')
            if not reconnect:
                raise
        except (ValueError, RuntimeError):
            status.set('error')
            raise  # Configuration failures require operator intervention.
        finally:
            if readings is not None:
                readings.close()
        if restart_after is not None:
            if stop.wait(restart_after):
                return
            continue
        notify(f'Reader unavailable. Retrying in {delay} seconds; queued evidence retained.')
        if stop.wait(delay):
            return
        delay = min(60, delay * 2)
