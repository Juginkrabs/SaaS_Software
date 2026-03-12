import importlib.util
import pathlib
import sys
import types
import unittest
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parents[1]

def load_module(name: str, rel: str):
    pkg = sys.modules.get("saas")
    if pkg is None:
        pkg = types.ModuleType("saas")
        pkg.__path__ = [str(ROOT / "saas")]
        sys.modules["saas"] = pkg
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

money = load_module("saas.money", "saas/money.py")

class MoneyTests(unittest.TestCase):
    def test_to_decimal(self):
        self.assertEqual(money.to_decimal("12,34"), Decimal("12.34"))
        self.assertEqual(money.to_decimal(None), Decimal("0"))

    def test_quantize_money(self):
        self.assertEqual(money.quantize_money("12.345"), Decimal("12.35"))

    def test_quantize_rate(self):
        self.assertEqual(money.quantize_rate("19"), Decimal("19.0000"))

    def test_quantize_qty(self):
        self.assertEqual(money.quantize_qty("1.23456"), Decimal("1.2346"))

if __name__ == "__main__":
    unittest.main()
