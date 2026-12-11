import pytest

from sweetlands import paths


@pytest.fixture
def private(tmp_path, monkeypatch):
    root = tmp_path / "private"
    root.mkdir()
    (root / "config.toml").write_text(
        '[paths]\nsource_save = "source/save.json"\nabsolute = "'
        + (tmp_path / "elsewhere").as_posix()
        + '"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(root))
    paths._load_config.cache_clear()
    return root


def test_private_dir_from_env(private):
    assert paths.private_dir() == private
    assert paths.has_private_data()


def test_private_path_resolves_relative_and_absolute(private, tmp_path):
    assert paths.private_path("source_save") == private / "source/save.json"
    assert paths.private_path("absolute") == tmp_path / "elsewhere"


def test_missing_key_raises(private):
    with pytest.raises(paths.PrivateDataMissing):
        paths.private_path("nope")


def test_missing_directory_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path / "absent"))
    with pytest.raises(paths.PrivateDataMissing):
        paths.private_dir()
    assert not paths.has_private_data()
