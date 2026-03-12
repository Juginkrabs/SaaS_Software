import importlib.util
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

MODULE_PATH = Path(__file__).resolve().parents[1] / 'saas' / 'services' / 'page_state.py'
spec = importlib.util.spec_from_file_location('page_state_test_module', MODULE_PATH)
page_state = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(page_state)

clamp_allowed = page_state.clamp_allowed
compute_income_stats = page_state.compute_income_stats
month_keys = page_state.month_keys
normalize_choice = page_state.normalize_choice
normalize_page = page_state.normalize_page
parse_flexible_date = page_state.parse_flexible_date
parse_int_arg = page_state.parse_int_arg


class PageStateTests(unittest.TestCase):
    def test_parse_int_arg(self):
        self.assertEqual(parse_int_arg('12', 1), 12)
        self.assertEqual(parse_int_arg('x', 7), 7)

    def test_normalize_choice(self):
        self.assertEqual(normalize_choice('ACTIVE', {'active', 'inactive'}), 'active')
        self.assertEqual(normalize_choice('broken', {'active', 'inactive'}, 'active'), 'active')
        self.assertEqual(clamp_allowed(50, (25, 50, 100), 25), 50)
        self.assertEqual(clamp_allowed(10, (25, 50, 100), 25), 25)

    def test_parse_flexible_date(self):
        self.assertEqual(parse_flexible_date('2026-03-08').isoformat(), '2026-03-08')
        self.assertEqual(parse_flexible_date('08.03.2026').isoformat(), '2026-03-08')
        self.assertIsNone(parse_flexible_date(''))
        self.assertIsNone(parse_flexible_date('not-a-date'))

    def test_normalize_page(self):
        self.assertEqual(normalize_page(5, 50, 120), 3)
        self.assertEqual(normalize_page(1, 50, 0), 1)

    def test_compute_income_stats(self):
        rows = [
            SimpleNamespace(status='booked', gross_amount=119.0, net_amount=100.0, vat_amount=19.0, category='Beratung', payment_method='SEPA', date=date(2026, 3, 1), customer_id=1),
            SimpleNamespace(status='void', gross_amount=50.0, net_amount=42.0, vat_amount=8.0, category='Ignore', payment_method='Cash', date=date(2026, 3, 2), customer_id=2),
            SimpleNamespace(status='booked', gross_amount=238.0, net_amount=200.0, vat_amount=38.0, category='Beratung', payment_method='PayPal', date=date(2026, 3, 2), customer_id=1),
        ]
        customers = [SimpleNamespace(id=1, name='Acme GmbH')]
        stats = compute_income_stats(rows, customers)
        self.assertEqual(stats['total_gross'], 357.0)
        self.assertEqual(stats['total_net'], 300.0)
        self.assertEqual(stats['total_vat'], 57.0)
        self.assertEqual(stats['top_categories'][0][0], 'Beratung')
        self.assertEqual(stats['top_customers'][0]['name'], 'Acme GmbH')
        self.assertEqual(len(stats['series']), 2)

    def test_month_keys(self):
        self.assertEqual(month_keys(date(2026, 3, 8), months=3), ['2026-01', '2026-02', '2026-03'])


if __name__ == '__main__':
    unittest.main()
