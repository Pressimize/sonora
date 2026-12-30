import pytest

from sonora.auth import TokenStore
from tests.fakes import TOKEN_A, TOKEN_B


def test_each_client_token_is_recognised(tmp_path):
    path = tmp_path / "tokens"
    path.write_text(f"# clients\nvox:{TOKEN_A}\n\nverba:{TOKEN_B}\n")
    store = TokenStore.from_file(str(path))
    assert store.authenticate(f"Bearer {TOKEN_A}") == "vox"
    assert store.authenticate(f"bearer {TOKEN_B}") == "verba"


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", f"Basic {TOKEN_A}", TOKEN_A,
                                    f"Bearer {TOKEN_A}x", "Bearer ümlaut"])
def test_wrong_headers_are_refused(header):
    assert TokenStore({"vox": TOKEN_A}).authenticate(header) is None


@pytest.mark.parametrize("content", ["", "# only a comment\n", "vox\n", "vox:short\n",
                                     f"vox:{TOKEN_A}\nvox:{TOKEN_B}\n", f"a:{TOKEN_A}\nb:{TOKEN_A}\n"])
def test_bad_token_files_fail_closed_without_quoting_secrets(tmp_path, content):
    path = tmp_path / "tokens"
    path.write_text(content)
    with pytest.raises(ValueError) as error:
        TokenStore.from_file(str(path))
    assert TOKEN_A not in str(error.value) and "short" not in str(error.value).replace("shorter", "")
