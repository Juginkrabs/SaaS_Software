import unittest

from saas.services.premium_control import DEFAULT_BRAND_EXTRAS, THEME_PRESETS, merge_brand_extras, readiness_bucket, readiness_tone, upsert_brand_extras
from saas.models import CompanyModuleConfig


class PremiumControlHelpersTest(unittest.TestCase):
    def test_readiness_bucket_mapping(self):
        self.assertEqual(readiness_bucket(90), 'excellent')
        self.assertEqual(readiness_bucket(70), 'good')
        self.assertEqual(readiness_bucket(50), 'attention')
        self.assertEqual(readiness_bucket(10), 'critical')
        self.assertEqual(readiness_tone(90), 'success')
        self.assertEqual(readiness_tone(50), 'warning')

    def test_merge_brand_extras_defaults(self):
        merged = merge_brand_extras({})
        self.assertEqual(merged['portal_label'], DEFAULT_BRAND_EXTRAS['portal_label'])
        self.assertIn('clean', THEME_PRESETS)
        self.assertIn('brand_accent', THEME_PRESETS['clean'])

    def test_upsert_brand_extras_writes_branding_block(self):
        row = CompanyModuleConfig(company_id=1, enabled_json=[], config_json={})
        updated = upsert_brand_extras(row, {'portal_label': 'Mein Portal', 'support_email': 'hello@example.com'})
        self.assertEqual(updated.config_json['branding']['portal_label'], 'Mein Portal')
        self.assertEqual(updated.config_json['branding']['support_email'], 'hello@example.com')
        self.assertEqual(updated.config_json['branding']['primary_cta_label'], DEFAULT_BRAND_EXTRAS['primary_cta_label'])


if __name__ == '__main__':
    unittest.main()
