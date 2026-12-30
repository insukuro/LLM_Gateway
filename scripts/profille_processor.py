import cProfile
import pstats
import io
from app.application.processor import CheckProcessor
from app.domain.blacklist import Blacklist
from app.infrastructure.filters import ALL_FILTERS


def profile_processor(text: str, label: str) -> None:
    processor = CheckProcessor(blacklist=Blacklist.empty(), filters=ALL_FILTERS)
    fragments = [{"id": "f1", "text": text}]

    # warmup
    processor.process(fragments)

    pr = cProfile.Profile()
    pr.enable()
    for _ in range(5):
        processor.process(fragments)
    pr.disable()

    print(f"\n=== profile: {label} ({len(text.encode('utf-8'))} B) ===")
    s = io.StringIO()
    pstats.Stats(pr, stream=s).sort_stats("cumtime").print_stats(20)
    print(s.getvalue())


def run_profiles() -> None:
    unit = "Почта: user@example.com, тел: +7 900 000-00-01. "
    for label, n in [("10KB", 10_000), ("50KB", 50_000), ("99KB", 99_000)]:
        text = (unit * (n // len(unit) + 1))[:n]
        profile_processor(text, label)

if __name__ == "__main__":
    run_profiles()