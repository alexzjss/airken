"""Certificado autoassinado persistido: getUserMedia só funciona em contexto seguro."""

from __future__ import annotations

import datetime
import ipaddress
import os
import socket
import ssl
from collections.abc import Sequence
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from airken.config import data_dir

# Cada renovação obriga a aceitar o aviso de novo. O iOS aceita até 825 dias em certificado
# confiado pelo usuário (o limite de 397 vale só para autoridades que já vêm no aparelho).
VALIDITY = datetime.timedelta(days=820)
RENEW_BEFORE = datetime.timedelta(days=30)


def _general_name(host: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        return x509.DNSName(host)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _is_usable(cert_path: Path, key_path: Path, required: Sequence[str]) -> bool:
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        if key.public_key() != cert.public_key():
            return False
        if cert.not_valid_after_utc - _now() < RENEW_BEFORE:
            return False
        if cert.not_valid_before_utc > _now():
            return False
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return all(_general_name(host) in san for host in required)
    except (OSError, ValueError, TypeError, x509.ExtensionNotFound):
        return False


def write_private(path: Path, data: bytes) -> None:
    temp = path.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    # Cria já restrito. No Windows o modo é ignorado: vale a ACL do %LOCALAPPDATA%.
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
    temp.replace(path)


def _previous_ips(cert_path: Path) -> list[str]:
    """IPs do certificado anterior: voltar a uma rede conhecida não pede certificado novo."""
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (OSError, ValueError, x509.ExtensionNotFound):
        return []
    return [str(ip) for ip in san.get_values_for_type(x509.IPAddress)][:8]


def ensure_certificate(
    required: Sequence[str], extra: Sequence[str] = (), directory: Path | None = None
) -> tuple[Path, Path]:
    """Devolve (certificado, chave), gerando de novo só quando preciso.

    Reaproveitar importa: cada certificado novo obriga a aceitar o aviso no celular outra vez.
    ``required`` precisa estar no SAN; ``extra`` entra só quando um novo é gerado.
    """
    directory = directory or data_dir() / "certs"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert_path, key_path = directory / "server.crt", directory / "server.key"
    if _is_usable(cert_path, key_path, required):
        return cert_path, key_path

    name = socket.gethostname()
    mdns = f"{name.split('.')[0]}.local"  # permite usar o nome no lugar do IP (config host)
    hosts = [*required, *extra, *_previous_ips(cert_path), "127.0.0.1", "localhost", name, mdns]
    names = []
    for host in dict.fromkeys(hosts):
        try:
            names.append(_general_name(host))
        except ValueError:  # nome de máquina com caracteres não ASCII
            continue

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "airken")])
    start = _now() - datetime.timedelta(days=1)  # tolera relógio do celular atrasado
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + VALIDITY)
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    write_private(
        key_path,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


def server_context(required: Sequence[str], extra: Sequence[str] = ()) -> ssl.SSLContext:
    cert_path, key_path = ensure_certificate(required, extra)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_path, key_path)
    return context
