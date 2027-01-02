"""Takes jobs and collects videos: python -m hosted.worker. Stub: the jobs part fills this in (docs/hosted.md)."""
import signal, threading

if __name__ == "__main__":
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *_: stop.set())
    stop.wait()
