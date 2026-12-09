import pytest
from localguide.models import NetworkPolicyError, OllamaGenerator, assert_local


def test_loopback_allowed():
    assert_local("http://127.0.0.1:11434")
    assert_local("http://localhost:11434")


@pytest.mark.parametrize("url", ["http://10.0.0.5:11434", "http://8.8.8.8", "https://api.example.com"])
def test_remote_refused(url):
    with pytest.raises(NetworkPolicyError):
        OllamaGenerator(url)
