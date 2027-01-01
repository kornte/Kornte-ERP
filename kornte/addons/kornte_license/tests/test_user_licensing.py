"""Actual signed-lease + ORM tests. No mocked entitlement/counter service."""
import json
import os
import tempfile
import time
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from kornte import Command
from kornte.exceptions import AccessError, UserError
from kornte.tests import TransactionCase, HttpCase, tagged
from ..services.license_documents import (
    _b64url, public_jwk, public_key_thumbprint,
)
from ._test_crypto_fixture import sign_test_lease as sign_lease


class RuntimeSeatFixture:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Runtime = cls.env['kornte.local.license'].sudo()
        cls.Users = cls.env['res.users'].sudo().with_context(no_reset_password=True)
        cls.internal = cls.env.ref('base.group_user')
        cls.portal = cls.env.ref('base.group_portal')
        cls.temp = cls.enterClassContext(tempfile.TemporaryDirectory())
        signer = Ed25519PrivateKey.generate()
        instance = Ed25519PrivateKey.generate()
        pem = lambda key: key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption())
        raw = instance.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        cls.raw = raw
        for name, data in (
            ('identity.json', json.dumps({'deployment_uuid': 'seat-test', 'deployment_type': 'local'}).encode()),
            ('instance.pem', pem(instance)),
            ('jwks.json', json.dumps({'keys': [public_jwk(signer, 'seat-test-key')]}).encode()),
        ):
            path = os.path.join(cls.temp, name)
            with open(path, 'wb') as stream:
                stream.write(data)
            os.chmod(path, 0o600)
        cls.enterClassContext(patch.dict(os.environ, {
            'KORNTE_LICENSE_SIGNING_KEY': pem(signer).decode(),
            'KORNTE_LICENSE_SIGNING_KID': 'seat-test-key',
            'KORNTE_LICENSE_ISSUER': 'https://license.example.test',
            'KORNTE_LICENSE_DEPLOYMENT_ID_FILE': os.path.join(cls.temp, 'identity.json'),
            'KORNTE_LICENSE_INSTANCE_PRIVATE_KEY_FILE': os.path.join(cls.temp, 'instance.pem'),
            'KORNTE_LICENSE_PUBLIC_JWKS_FILE': os.path.join(cls.temp, 'jwks.json'),
            'KORNTE_LICENSE_HOST_STATE_FILE': '',
        }))
        cls.local = cls.Runtime.search([], limit=1) or cls.Runtime.create({})
        cls.baseline = cls.Runtime._seat_count()

    def _lease(self, slots=1, exp=None, legacy=False):
        now = int(time.time())
        claims = {
            'iss': 'https://license.example.test', 'aud': 'kornte-runtime', 'sub': 'test-customer',
            'deployment_uuid': 'seat-test', 'deployment_type': 'local',
            'instance_public_key': _b64url(self.raw), 'cnf': {'jkt': public_key_thumbprint(self.raw)},
            'iat': now - 10, 'nbf': now - 10, 'exp': exp or now + 300,
            'seq': self.local.last_sequence + 1,
            'entitlements': {} if legacy else {'users.internal': {'enabled': True, 'quantity': self.baseline + slots}},
        }
        self.local.write({'lease_token': sign_lease(claims)})
        return claims

    def _vals(self, login, active=True, portal=False):
        return {'name': login, 'login': login, 'active': active,
                'group_ids': [Command.set([(self.portal if portal else self.internal).id])]}

    def _new(self, login, **kw):
        return self.Users.create(self._vals(login, **kw))



@tagged('post_install', '-at_install')
class TestRuntimeUserSeats(RuntimeSeatFixture, TransactionCase):
    def test_capacity_and_create_overflow(self):
        self._lease()
        self._new('seat-first')
        self.assertEqual(self.local.seat_usage, self.baseline + 1)
        with self.assertRaises(UserError):
            self._new('seat-overflow')
        self.assertFalse(self.Users.search([('login', '=', 'seat-overflow')]))

    def test_reactivation_rejected_then_deactivation_releases(self):
        self._lease()
        first = self._new('seat-active')
        archived = self._new('seat-archived', active=False)
        with self.assertRaises(UserError):
            archived.active = True
        first.active = False
        archived.active = True
        self.assertTrue(archived.active)
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 1)

    def test_bulk_create_and_import_context_are_atomic(self):
        self._lease()
        with self.assertRaises(UserError):
            self.Users.with_context(import_file=True).create([
                self._vals('bulk-1'), self._vals('bulk-2'),
            ])
        self.assertFalse(self.Users.search([('login', 'in', ['bulk-1', 'bulk-2'])]))

    def test_portal_excluded_and_promotion_checked(self):
        self._lease()
        self._new('one-internal')
        visitor = self._new('one-portal', portal=True)
        self.assertTrue(visitor.share)
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 1)
        with self.assertRaises(UserError):
            visitor.group_ids = [Command.set([self.internal.id])]
        self.assertTrue(visitor.share)

    def test_implied_group_promotion_checked(self):
        self._lease()
        visitor = self._new('implied-visitor', portal=True)
        self._new('implied-full')
        custom = self.env['res.groups'].create({'name': 'Seat test role'})
        visitor.group_ids = [Command.set([custom.id])]
        with self.assertRaises(UserError):
            custom.implied_ids = [Command.link(self.internal.id)]
        self.assertTrue(visitor.share)

    def test_multicompany_counts_once_and_no_company_bypass(self):
        self._lease()
        company = self.env['res.company'].create({'name': 'Seat company B'})
        first = self._new('multi-first')
        first.company_ids = [Command.link(company.id)]
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 1)
        with self.assertRaises(UserError):
            self.Users.create(dict(self._vals('multi-overflow'), company_id=company.id,
                                   company_ids=[Command.set([company.id])]))

    def test_sudo_and_fake_context_do_not_bypass(self):
        self._lease()
        self._new('admin-full')
        with self.assertRaises(UserError):
            self.Users.sudo().with_context(skip_license=True, install_mode=True).create(self._vals('sudo-overflow'))

    def test_signed_upgrade_opens_slot(self):
        self._lease()
        self._new('upgrade-1')
        self._lease(slots=2)
        self._new('upgrade-2')
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 2)

    def test_tampered_or_expired_lease_freezes_expansion_not_deactivation(self):
        self._lease()
        user = self._new('expired-user')
        self._lease(exp=int(time.time()) - 1)
        with self.assertRaises(UserError):
            self._new('expired-overflow')
        user.active = False
        self.assertFalse(user.active)
        self.local.lease_token = 'invalid.token.signature'
        with self.assertRaises(UserError):
            self._new('tampered-overflow')

    def test_audit_is_immutable_and_admin_only(self):
        self._lease()
        user = self._new('audit-user')
        event = self.env['kornte.runtime.seat.event'].sudo().search([], order='id desc', limit=1)
        self.assertTrue(event)
        with self.assertRaises(AccessError):
            event.write({'operation': 'rewritten'})
        with self.assertRaises(AccessError):
            event.unlink()
        with self.assertRaises(AccessError):
            self.env['kornte.runtime.seat.event'].with_user(user).search([])

    def test_legacy_status_is_honest(self):
        self._lease(legacy=True)
        self.assertIn('Legacy', self.Runtime._seat_policy()['status'])
        self._new('legacy-user')

    def test_issuer_records_do_not_grant_runtime_capacity(self):
        self._lease()
        self._new('issuer-full')
        with self.assertRaises(UserError):
            self._new('issuer-overflow')
        self.assertEqual(self.Runtime._seat_policy()['capacity'], self.baseline + 1)

    def test_exact_25_to_26_boundary(self):
        self.assertLess(self.baseline, 25)
        self._lease(slots=25 - self.baseline)
        remaining = 25 - self.baseline
        created = self.Users.create([self._vals('capacity25-%s' % n) for n in range(remaining)])
        self.assertEqual(self.Runtime._seat_count(), 25)
        with self.assertRaises(UserError):
            self._new('capacity26-rejected')
        created[0].active = False
        self._new('capacity25-replacement')
        self.assertEqual(self.Runtime._seat_count(), 25)

    def test_real_import_loader_enforces(self):
        self._lease()
        self._new('import-full')
        result = self.Users.load(['name', 'login', 'group_ids/id'], [
            ['Imported overflow', 'loader-overflow', 'base.group_user'],
        ])
        self.assertFalse(result.get('ids'))
        self.assertTrue(result.get('messages'))
        self.assertFalse(self.Users.search([('login', '=', 'loader-overflow')]))

    def test_internal_service_accounts_count(self):
        self._lease()
        self._new('integration-service')
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 1)
        with self.assertRaises(UserError):
            self._new('second-integration-service')

    def test_clearing_bound_lease_or_legacy_downgrade_cannot_bypass(self):
        self._lease()
        self._new('binding-full')
        self.assertTrue(self.local.seat_policy_bound)
        self.local.lease_token = False
        with self.assertRaises(UserError):
            self._new('cleared-overflow')
        self._lease(legacy=True)
        with self.assertRaises(UserError):
            self._new('legacy-downgrade-overflow')
        with self.assertRaises(AccessError):
            self.local.write({'seat_policy_bound': False})


@tagged('post_install', '-at_install')
class TestRuntimeSeatsRpc(RuntimeSeatFixture, HttpCase):
    def test_real_jsonrpc_create_obeys_signed_capacity(self):
        self._lease()
        self._new('rpc-fills-last-slot')
        self.env.ref('base.user_admin').password = 'seat-rpc-admin'
        self.authenticate('admin', 'seat-rpc-admin')
        response = self.url_open('/web/dataset/call_kw/res.users/create',
            data=json.dumps({'jsonrpc': '2.0', 'method': 'call', 'id': 1,
                'params': {'model': 'res.users', 'method': 'create',
                           'args': [self._vals('rpc-overflow')], 'kwargs': {}}}),
            headers={'Content-Type': 'application/json'})
        body = response.json()
        self.assertIn('error', body, body)
        self.assertIn('activation refused', body['error']['data']['message'])
        self.assertFalse(self.Users.search([('login', '=', 'rpc-overflow')]))
        self.assertEqual(self.Runtime._seat_count(), self.baseline + 1)
