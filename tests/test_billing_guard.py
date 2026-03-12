import importlib.util
import pathlib
import sys
import types
import unittest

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

load_module("saas.runtime_flags", "saas/runtime_flags.py")
billing_guard = load_module("saas.billing_guard", "saas/billing_guard.py")

class BillingGuardTests(unittest.TestCase):
    def test_paid_plan_requires_provider(self):
        self.assertTrue(billing_guard.plan_requires_provider("pro"))
        self.assertTrue(billing_guard.plan_requires_provider("premium"))
        self.assertFalse(billing_guard.plan_requires_provider("basic"))

    def test_dev_can_fallback(self):
        self.assertTrue(
            billing_guard.can_activate_without_provider(
                "pro",
                {"APP_ENV": "development"},
            )
        )

    def test_production_blocks_paid_fallback(self):
        self.assertFalse(
            billing_guard.can_activate_without_provider(
                "premium",
                {"APP_ENV": "production"},
            )
        )
        self.assertTrue(
            billing_guard.can_activate_without_provider(
                "basic",
                {"APP_ENV": "production"},
            )
        )

if __name__ == "__main__":
    unittest.main()
