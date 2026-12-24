"""Check GigaChat TLS without sending credentials or HTTP requests."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import ssl
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.model_api import public_addresses


def check(host, port, cafile=None):
    try:
        context = ssl.create_default_context(cafile=cafile)
        addresses = public_addresses(host, port)
        with socket.create_connection((addresses[0], port), timeout=12) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
                return {'ok': True, 'issuer': cert.get('issuer'),
                        'leaf_sha256': hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()}
    except ssl.SSLCertVerificationError as exc:
        return {'ok': False, 'kind': 'certificate', 'code': exc.verify_code, 'reason': exc.verify_message}
    except (OSError, ValueError) as exc:
        return {'ok': False, 'kind': 'connection_or_ca', 'reason': str(exc)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ca-file', required=True)
    args = parser.parse_args()
    results = {}
    for host, port in (('api.giga.chat', 443), ('ngw.devices.sberbank.ru', 9443)):
        results[host] = {'system': check(host, port), 'configured_ca': check(host, port, args.ca_file)}
    print(json.dumps(results, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
