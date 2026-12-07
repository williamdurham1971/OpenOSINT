import re
from pathlib import Path

import pytest

from football_agent.crm import dossier


@pytest.mark.parametrize("pid", ["../clubs/inter", "..", "a/b", "X Y", ""])
def test_raw_player_rejects_traversal(pid):
    with pytest.raises(KeyError):
        dossier._raw_player(pid)


def test_sources_block_javascript_urls():
    html = dossier._sources(["javascript:alert(1)", "https://example.org/a?b=<c>"])
    assert 'href="javascript' not in html
    assert 'href="https://example.org/a?b=&lt;c&gt;"' in html


def test_index_html_uses_safe_url_for_hrefs():
    src = (Path(dossier.__file__).parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    assert not re.search(r'href="\$\{esc\(', src)
