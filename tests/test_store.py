from xiaotudou.config import Store
from xiaotudou.models import Account, BrowserKind, Settings


def test_accounts_roundtrip(tmp_path):
    store = Store(tmp_path)
    assert store.load_accounts() == []
    a = Account.new("测试店铺", BrowserKind.EDGE)
    store.save_accounts([a])
    assert store.load_accounts() == [a]


def test_settings_roundtrip_and_defaults(tmp_path):
    store = Store(tmp_path)
    assert store.load_settings() == Settings()
    s = Settings(last_account_id="abc", auto_popup_interval_sec=30, auto_popup_indices=[1, 3])
    store.save_settings(s)
    assert store.load_settings() == s


def test_broken_file_is_backed_up(tmp_path):
    store = Store(tmp_path)
    store.accounts_path.write_text("{坏掉的 json", encoding="utf-8")
    assert store.load_accounts() == []
    assert any(p.name.startswith("accounts.json.broken-") for p in tmp_path.iterdir())


def test_unknown_settings_keys_ignored(tmp_path):
    store = Store(tmp_path)
    store.settings_path.write_text('{"hide_browser": true, "future_key": 1}', encoding="utf-8")
    s = store.load_settings()
    assert s.hide_browser is True
