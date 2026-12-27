"""Run the real service in a separate process with an injected slow detector.

Used only by test_failure_modes.py: a process can be killed, an in-process app cannot.
"""

import sys
import time

import uvicorn

import app.detector.stub as detector_pipeline
from app.main import app

SLOW_MARKER = "slow-marker"


def main() -> None:
    original = detector_pipeline.detect_all

    def detect_all(text):
        if SLOW_MARKER in text:
            time.sleep(float(sys.argv[2]))
        return original(text)

    detector_pipeline.detect_all = detect_all
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
