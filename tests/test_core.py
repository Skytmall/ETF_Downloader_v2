import sys
import tempfile
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

from core.config import TaskConfig
from core.calendar import sessions, previous_session
from core.tasks import TaskControl, TaskCancelled

def main():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.json"

        config = TaskConfig(
            etf_codes=["0050", "00878", "0050"],
            start_date="2026-01-03",
            end_date="2026-12-02",
            download_mode="test"
        )

        config.save(path)
        loaded = TaskConfig.load(path)

        assert loaded.etf_codes == ["0050", "00878"]
        assert loaded.download_mode == "test"

    print("Config round trip: PASS")

    days = sessions("2026-11-24", "2026-12-02")
    assert days
    assert previous_session(days[0]) < days[0]
    print("Trading calendar: PASS")

    control = TaskControl()
    control.checkpoint()
    control.pause()
    assert control.paused
    control.resume()
    assert not control.paused
    control.cancel()

    try:
        control.checkpoint()
    except TaskCancelled:
        print("Task control: PASS")
    else:
        raise AssertionError("Cancellation failed")

if __name__ == "__main__":
    main()
