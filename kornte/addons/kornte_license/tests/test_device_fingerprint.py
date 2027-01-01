from kornte.tests import TransactionCase, tagged

from ..services.device_fingerprint import compute_device_fingerprint, calculate_fingerprint_similarity


@tagged('post_install', '-at_install')
class TestDeviceFingerprint(TransactionCase):
    def test_normalization_and_comparison(self):
        first = {'hostname': 'NODE A', 'machine_id': 'machine-1', 'architecture': 'x86_64'}
        same = {'hostname': ' node a ', 'machine_id': 'machine-1', 'architecture': 'x86_64'}
        other = {'hostname': 'node b', 'machine_id': 'machine-2', 'architecture': 'arm64'}
        fingerprint = compute_device_fingerprint(first)
        self.assertEqual(fingerprint, compute_device_fingerprint(same))
        self.assertEqual(calculate_fingerprint_similarity(fingerprint, fingerprint), 1.0)
        self.assertEqual(calculate_fingerprint_similarity(fingerprint, compute_device_fingerprint(other), first, other), 0.0)
