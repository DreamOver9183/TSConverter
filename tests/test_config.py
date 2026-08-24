"""設定持久化的測試。

重點是「壞掉的設定檔不該讓程式開不起來」。
"""

from __future__ import annotations

from pathlib import Path

from tsconverter.config import Settings, default_workers


class TestDefaults:
    def test_workers_defaults_to_a_sane_number(self) -> None:
        """轉碼吃滿 CPU，開太多只會互相搶資源。"""
        assert 1 <= default_workers() <= 4

    def test_zero_workers_is_replaced_by_the_default(self) -> None:
        assert Settings(workers=0).workers == default_workers()

    def test_negative_workers_is_replaced_too(self) -> None:
        assert Settings(workers=-5).workers >= 1


class TestRoundTrip:
    def test_saved_settings_come_back(self, tmp_path: Path) -> None:
        path = tmp_path / "config.json"
        Settings(workers=3, merge_segments=True, appearance="dark").save(path)
        loaded = Settings.load(path)
        assert loaded.workers == 3
        assert loaded.merge_segments is True
        assert loaded.appearance == "dark"

    def test_save_creates_missing_directories(self, tmp_path: Path) -> None:
        path = tmp_path / "deep" / "nested" / "config.json"
        Settings().save(path)
        assert path.is_file()


class TestResilience:
    def test_missing_file_returns_defaults(self, tmp_path: Path) -> None:
        assert Settings.load(tmp_path / "nope.json").workers >= 1

    def test_corrupt_json_returns_defaults(self, tmp_path: Path) -> None:
        """設定檔壞掉是小事，不該讓程式開不起來。"""
        path = tmp_path / "config.json"
        path.write_text("{ this is not json", encoding="utf-8")
        assert Settings.load(path).workers >= 1

    def test_non_object_json_returns_defaults(self, tmp_path: Path) -> None:
        path = tmp_path / "config.json"
        path.write_text("[1, 2, 3]", encoding="utf-8")
        assert Settings.load(path).workers >= 1

    def test_unknown_keys_are_ignored(self, tmp_path: Path) -> None:
        """舊版或未來版本寫入的欄位不該讓載入失敗。"""
        path = tmp_path / "config.json"
        path.write_text('{"workers": 2, "from_the_future": true}', encoding="utf-8")
        assert Settings.load(path).workers == 2

    def test_save_to_unwritable_path_does_not_raise(self, tmp_path: Path) -> None:
        blocker = tmp_path / "blocker"
        blocker.write_text("i am a file", encoding="utf-8")
        Settings().save(blocker / "config.json")  # 不該丟例外
