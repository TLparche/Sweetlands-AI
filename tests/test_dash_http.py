import json
import re
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from sweetlands.dash.server import DashboardServer


def test_loopback_page_and_live_summary(tmp_path):
    with DashboardServer(tmp_path, 0) as server:
        assert server.server_address[0] == "127.0.0.1"
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with urlopen(server.url, timeout=5) as response:
                assert response.headers.get_content_type() == "text/html"
                page = response.read().decode()
                assert "학습 기록 없음" in page
                assert "<svg" in page
                assert not re.search(r"https?://", page, re.IGNORECASE)
            api = server.url + "api/summary"
            with urlopen(api, timeout=5) as response:
                assert response.headers.get_content_type() == "application/json"
                assert json.load(response)["updated_at"] is None
            folder = tmp_path / "runs" / "live" / "eval"
            folder.mkdir(parents=True)
            (folder / "sample.json").write_text(
                json.dumps(
                    {
                        "episodes": [
                            {"character": None, "score": 250},
                            {"character": None, "score": 301},
                        ]
                    }
                )
            )
            with urlopen(api, timeout=5) as response:
                summary = json.load(response)
                assert summary["best"]["gt250"] == 0.5
                assert summary["best"]["gt300"] == 0.5
                assert summary["runs"][0]["name"] == "live"
            with pytest.raises(HTTPError) as error:
                urlopen(server.url + "config.toml", timeout=5)
            assert error.value.code == 404
        finally:
            server.shutdown()
            thread.join(timeout=5)
