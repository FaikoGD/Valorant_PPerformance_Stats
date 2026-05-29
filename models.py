from __future__ import annotations

from dataclasses import dataclass, asdict
import re


@dataclass(frozen=True)
class Account:
    label: str
    name: str
    tag: str
    region: str
    platform: str

    @property
    def key(self) -> str:
        return make_account_key(self.name, self.tag, self.region, self.platform)

    @property
    def display(self) -> str:
        label = self.label.strip() or f"{self.name}#{self.tag}"
        return f"{label} — {self.name}#{self.tag} [{self.region}/{self.platform}]"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Account":
        return cls(
            label=str(data.get("label") or data.get("name") or "Player"),
            name=str(data.get("name") or ""),
            tag=str(data.get("tag") or ""),
            region=str(data.get("region") or "eu"),
            platform=str(data.get("platform") or "pc"),
        )


def make_account_key(name: str, tag: str, region: str, platform: str) -> str:
    return f"{name.strip().lower()}#{tag.strip().lower()}:{region.strip().lower()}:{platform.strip().lower()}"


def safe_player_filename(account: Account) -> str:
    raw = f"{account.name}_{account.tag}_{account.region}_{account.platform}".strip().lower()
    safe = re.sub(r"[^a-z0-9._-]+", "_", raw)
    safe = re.sub(r"_+", "_", safe).strip("_.")
    return safe or "player"
