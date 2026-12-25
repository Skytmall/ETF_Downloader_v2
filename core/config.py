from dataclasses import dataclass, field, asdict
from datetime import date
from pathlib import Path
import json

@dataclass
class TaskConfig:
    etf_codes: list[str] = field(default_factory=list)
    start_date: str = field(
        default_factory=lambda: date.today().replace(day=1).isoformat()
    )
    end_date: str = field(
        default_factory=lambda: date.today().isoformat()
    )
    download_mode: str = "missing"
    cooldown: float = 3.0
    auto_start: bool = False

    download_directory: str = ""

    def validate(self):
        start = date.fromisoformat(self.start_date)
        end = date.fromisoformat(self.end_date)

        if start > end:
            raise ValueError("開始日期晚於結束日期")

        if self.download_mode not in {
            "missing", "rebuild", "test", "compare"
        }:
            raise ValueError("無效的下載模式")

        if self.cooldown < 0:
            raise ValueError("冷卻時間不能為負數")

        if not all(
            isinstance(code, str)
            and code.isascii()
            and code.isalnum()
            for code in self.etf_codes
        ):
            raise ValueError("無效的 ETF 代號")

        self.etf_codes = list(dict.fromkeys(self.etf_codes))
        return self

    @classmethod
    def load(cls, path):
        data = json.loads(
            Path(path).read_text(encoding="utf-8-sig")
        )
        return cls(**data).validate()

    def save(self, path):
        self.validate()
        Path(path).write_text(
            json.dumps(
                asdict(self),
                ensure_ascii=False,
                indent=4
            ),
            encoding="utf-8"
        )
