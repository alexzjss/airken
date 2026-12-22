"""Certificado, escolha de IP e ajustes de SDP."""

import datetime
import ipaddress
import os

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from airken.capture import cert, net
from airken.capture.sdp import tune_answer


def _load(path):
    return x509.load_pem_x509_certificate(path.read_bytes())


def _san_ips(certificate):
    san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return san.get_values_for_type(x509.IPAddress)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path))
    return tmp_path


def test_certificate_meets_ios_requirements(home):
    cert_path, key_path = cert.ensure_certificate(["192.168.0.10"], ["10.0.0.2"])
    certificate = _load(cert_path)
    assert cert_path.parent == home / "certs"
    validity = certificate.not_valid_after_utc - certificate.not_valid_before_utc
    assert validity <= datetime.timedelta(days=825)
    usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in usage
    for ip in ("192.168.0.10", "10.0.0.2", "127.0.0.1"):
        assert ipaddress.ip_address(ip) in _san_ips(certificate)
    if os.name == "posix":
        assert key_path.stat().st_mode & 0o777 == 0o600


def test_certificate_is_reused_until_ip_or_expiry_changes(monkeypatch):
    path, _ = cert.ensure_certificate(["192.168.0.10"])
    first = _load(path).serial_number
    assert _load(cert.ensure_certificate(["192.168.0.10"])[0]).serial_number == first

    second = _load(cert.ensure_certificate(["192.168.0.11"])[0]).serial_number
    assert second != first
    # Voltar para a rede anterior não gera outro: o IP antigo continua no certificado.
    assert _load(cert.ensure_certificate(["192.168.0.10"])[0]).serial_number == second
    san = _load(path).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert any(name.endswith(".local") for name in san.get_values_for_type(x509.DNSName))

    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=800)
    monkeypatch.setattr(cert, "_now", lambda: later)
    assert _load(cert.ensure_certificate(["192.168.0.11"])[0]).serial_number != second


def test_corrupted_certificate_is_replaced():
    path, key = cert.ensure_certificate(["192.168.0.10"])
    key.write_bytes(b"lixo")
    cert.server_context(["192.168.0.10"])


@pytest.mark.parametrize(
    ("candidates", "default", "expected"),
    [
        # VPN dona da rota padrão não vence o Wi-Fi de casa
        ([("NordVPN Tunnel", "10.5.0.2"), ("Intel Wi-Fi 6", "192.168.1.7")], "10.5.0.2", 1),
        (
            [("VirtualBox Host-Only Ethernet Adapter", "192.168.56.1"), ("Wi-Fi", "10.0.0.4")],
            None,
            1,
        ),
        ([("vEthernet (WSL)", "172.20.0.1"), ("Realtek PCIe GbE", "192.168.0.3")], None, 1),
        ([("Ethernet", "169.254.3.3"), ("Wi-Fi", "172.16.0.9")], None, 1),
        ([("Wi-Fi", "192.168.0.3"), ("Ethernet", "192.168.1.3")], "192.168.1.3", 1),
        ([("TAP-Windows Adapter V9", "10.8.0.2"), ("Ethernet", "100.70.1.1")], None, 1),
    ],
)
def test_ip_choice(candidates, default, expected):
    assert net.rank_ips(candidates, default)[0] == candidates[expected][1]


def test_ip_choice_ignores_loopback_and_falls_back_to_default_route():
    assert net.rank_ips([("lo", "127.0.0.1")], None) == []
    assert net.rank_ips([], "192.168.0.2") == ["192.168.0.2"]


def test_answer_tuning():
    answer = "\r\n".join(
        [
            "m=video 9 UDP/TLS/RTP/SAVPF 102 96",
            "a=extmap:1 urn:ietf:params:rtp-hdrext:sdes:mid",
            "a=extmap:3 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time",
            "a=rtpmap:102 H264/90000",
            "a=rtcp-fb:102 goog-remb",
            "a=fmtp:102 packetization-mode=1;profile-level-id=42e01f",
            "a=rtpmap:96 VP8/90000",
            "",
        ]
    )
    tuned = tune_answer(answer)
    assert "abs-send-time" not in tuned and "goog-remb" not in tuned
    assert "profile-level-id=42e02a;x-google-start-bitrate=" in tuned
    assert "a=fmtp:96 x-google-start-bitrate=" in tuned
    assert "sdes:mid" in tuned and tuned.endswith("\r\n")
