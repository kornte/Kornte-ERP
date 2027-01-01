import base64
import json
import os
import tempfile
import time
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from kornte.tests import TransactionCase, tagged

# These services live in this module (kornte_license/services), not in kornte_engine: the old import
# path did not exist, so the whole test module failed to import and the suite could not be loaded at
# all on an installation that includes this module.
from ..services.anti_rollback import check_and_advance
from ..services.entitlements import entitlement_enabled
from ..services.license_documents import (
    instance_public_key_from_private_file, public_jwk,
    public_key_thumbprint, verify_lease,
)
from ._test_crypto_fixture import build_test_jwks as build_jwks, sign_test_lease as sign_lease


def _b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@tagged("post_install", "-at_install")
class TestKornteLocalLicense(TransactionCase):
    def test_entitlement_enabled_requires_explicit_boolean_or_positive_finite_quantity(self):
        self.assertTrue(entitlement_enabled(True))
        self.assertTrue(entitlement_enabled({"enabled": True, "quantity": 0}))
        self.assertTrue(entitlement_enabled({"quantity": 2}))
        self.assertTrue(entitlement_enabled(10 ** 1000))
        for value in (False, None, 0, -1, float("nan"), float("inf"), "2", {"quantity": True}, {"enabled": 1}):
            with self.subTest(value=value):
                self.assertFalse(entitlement_enabled(value))

    def test_host_high_water_state_detects_rollback_and_identity_mismatch(self):
        key = Ed25519PrivateKey.generate()
        raw_public = key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        other_key = Ed25519PrivateKey.generate()
        other_public = other_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        with tempfile.TemporaryDirectory() as directory:
            state_path = os.path.join(directory, "license-state.json")
            self.assertEqual(check_and_advance(state_path, "runtime-a", raw_public, 2, now=10000), 2)
            self.assertEqual(check_and_advance(state_path, "runtime-a", raw_public, 2, now=10001), 2)
            with self.assertRaisesRegex(ValueError, "sequence rollback"):
                check_and_advance(state_path, "runtime-a", raw_public, 1, now=10002)
            with self.assertRaisesRegex(ValueError, "identity"):
                check_and_advance(state_path, "runtime-b", raw_public, 2, now=10002)
            with self.assertRaisesRegex(ValueError, "identity"):
                check_and_advance(state_path, "runtime-a", other_public, 2, now=10002)
            self.assertEqual(check_and_advance(state_path, "runtime-a", raw_public, 2, now=9800), 2)
            # 10001 does not refresh the persisted timestamp (the refresh interval is
            # deliberately longer than one second), so its stored high-water mark is 10000.
            self.assertEqual(check_and_advance(state_path, "runtime-a", raw_public, 2, now=9700), 2)
            with self.assertRaisesRegex(ValueError, "clock moved backwards"):
                check_and_advance(state_path, "runtime-a", raw_public, 2, now=9699)
            self.assertEqual(os.stat(state_path).st_mode & 0o777, 0o600)

    def test_host_high_water_state_rejects_symlinks_and_unsafe_directories(self):
        key = Ed25519PrivateKey.generate()
        raw_public = key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        with tempfile.TemporaryDirectory() as directory:
            target = os.path.join(directory, "target.json")
            alias = os.path.join(directory, "alias.json")
            with open(target, "w", encoding="utf-8") as stream:
                stream.write("{}")
            os.chmod(target, 0o600)
            os.symlink(target, alias)
            with self.assertRaises(ValueError):
                check_and_advance(alias, "runtime", raw_public, 1, now=10000)
            os.chmod(directory, 0o777)
            with self.assertRaisesRegex(ValueError, "directory"):
                check_and_advance(os.path.join(directory, "state.json"), "runtime", raw_public, 1, now=10000)

    def test_jwks_rotation_publishes_active_and_public_overlap_only(self):
        active = Ed25519PrivateKey.generate()
        old = Ed25519PrivateKey.generate()
        active_pem = active.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        with patch.dict(os.environ, {
            "KORNTE_LICENSE_SIGNING_KEY": active_pem,
            "KORNTE_LICENSE_SIGNING_KID": "new-key",
            "KORNTE_LICENSE_OVERLAP_JWKS": json.dumps([public_jwk(old, "old-key")]),
        }, clear=False):
            jwks = build_jwks()
        self.assertEqual([item["kid"] for item in jwks["keys"]], ["new-key", "old-key"])
        self.assertNotIn("d", jwks["keys"][0])
        self.assertNotIn("d", jwks["keys"][1])

    def test_jwks_rotation_keeps_old_lease_verifiable(self):
        old = Ed25519PrivateKey.generate()
        new = Ed25519PrivateKey.generate()
        instance = Ed25519PrivateKey.generate()
        old_pem = old.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        new_pem = new.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        raw_instance = instance.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        now = int(time.time())
        claims = {
            "iss": "https://control.example.test", "aud": "kornte-runtime", "sub": "rotation-test",
            "deployment_uuid": "local-runtime-test", "deployment_type": "local",
            "instance_public_key": _b64url(raw_instance),
            "cnf": {"jkt": public_key_thumbprint(raw_instance)},
            "entitlements": {}, "seq": 1, "iat": now, "nbf": now, "exp": now + 300,
        }
        with patch.dict(os.environ, {
            "KORNTE_LICENSE_SIGNING_KEY": old_pem,
            "KORNTE_LICENSE_SIGNING_KID": "old-key",
            "KORNTE_LICENSE_OVERLAP_JWKS": "",
        }, clear=False):
            old_lease = sign_lease(claims)
        with patch.dict(os.environ, {
            "KORNTE_LICENSE_SIGNING_KEY": new_pem,
            "KORNTE_LICENSE_SIGNING_KID": "new-key",
            "KORNTE_LICENSE_OVERLAP_JWKS": json.dumps([public_jwk(old, "old-key")]),
        }, clear=False):
            self.assertEqual(
                verify_lease(old_lease, build_jwks(), "local-runtime-test", raw_instance,
                             expected_issuer="https://control.example.test")["sub"],
                "rotation-test",
            )

    def test_jwks_rotation_rejects_duplicate_key_ids(self):
        active = Ed25519PrivateKey.generate()
        active_pem = active.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        with patch.dict(os.environ, {
            "KORNTE_LICENSE_SIGNING_KEY": active_pem,
            "KORNTE_LICENSE_SIGNING_KID": "same-key",
            "KORNTE_LICENSE_OVERLAP_JWKS": json.dumps([public_jwk(active, "same-key")]),
        }, clear=False):
            with self.assertRaises(ValueError):
                build_jwks()

    def test_local_instance_key_requires_protected_regular_file(self):
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        descriptor, path = tempfile.mkstemp()
        try:
            os.fchmod(descriptor, 0o600)
            os.write(descriptor, pem)
            os.close(descriptor)
            expected = key.public_key().public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
            self.assertEqual(instance_public_key_from_private_file(path), expected)
            os.chmod(path, 0o644)
            with self.assertRaises(ValueError):
                instance_public_key_from_private_file(path)
        finally:
            try:
                os.close(descriptor)
            except OSError:
                pass
            if os.path.exists(path):
                os.unlink(path)

    def test_local_model_verifies_and_rejects_sequence_rollback(self):
        instance_private = Ed25519PrivateKey.generate()
        raw_public = instance_private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        instance_public_b64 = _b64url(raw_public)
        signer = Ed25519PrivateKey.generate()
        signer_pem = signer.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        now = int(time.time())
        claims = {
            "iss": "https://control.example.test", "aud": "kornte-runtime", "sub": "local-license-test",
            "org": "org-test", "subscription": "sub-test", "deployment_uuid": "local-runtime-test",
            "deployment_type": "local", "instance_public_key": instance_public_b64,
            "cnf": {"jkt": public_key_thumbprint(raw_public)},
            "entitlements": {"license.premium.test": {"enabled": True, "quantity": 2}},
            "seq": 1, "iat": now, "nbf": now - 30, "exp": now + 3600,
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            key_path = os.path.join(temp_dir, "instance.pem")
            identity_path = os.path.join(temp_dir, "deployment.json")
            jwks_path = os.path.join(temp_dir, "jwks.json")
            with open(key_path, "wb") as stream:
                stream.write(instance_private.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                ))
            with open(identity_path, "w", encoding="utf-8") as stream:
                json.dump({"deployment_uuid": "local-runtime-test", "deployment_type": "local"}, stream)
            with open(jwks_path, "w", encoding="utf-8") as stream:
                json.dump({"keys": [public_jwk(signer, "local-test-kid")]}, stream)
            for path in (key_path, identity_path):
                os.chmod(path, 0o600)
            config = {
                "KORNTE_LICENSE_INSTANCE_PRIVATE_KEY_FILE": key_path,
                "KORNTE_LICENSE_DEPLOYMENT_ID_FILE": identity_path,
                "KORNTE_LICENSE_PUBLIC_JWKS_FILE": jwks_path,
                "KORNTE_LICENSE_ISSUER": "https://control.example.test",
                "KORNTE_LICENSE_SIGNING_KEY": signer_pem,
                "KORNTE_LICENSE_SIGNING_KID": "local-test-kid",
            }
            with patch.dict(os.environ, config, clear=False):
                token = sign_lease(claims)
                local_license = self.env["kornte.local.license"].sudo().create({"lease_token": token})
                verified = local_license._validate_lease()
                self.assertEqual(verified["sub"], "local-license-test")
                self.assertTrue(local_license.has_entitlement("license.premium.test"))
                self.assertEqual(local_license.last_sequence, 1)
                local_license.write({"last_sequence": 2})
                self.assertFalse(local_license.has_entitlement("license.premium.test"))
