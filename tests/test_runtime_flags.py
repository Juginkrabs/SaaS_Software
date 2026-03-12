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

runtime_flags = load_module("saas.runtime_flags", "saas/runtime_flags.py")

class RuntimeFlagsTests(unittest.TestCase):
    def test_env_truthy(self):
        self.assertTrue(runtime_flags.env_truthy("1"))
        self.assertTrue(runtime_flags.env_truthy("true"))
        self.assertFalse(runtime_flags.env_truthy("0", default=True))
        self.assertFalse(runtime_flags.env_truthy(None, default=False))

    def test_normalized_database_url(self):
        self.assertEqual(
            runtime_flags.normalized_database_url("postgres://user:pw@localhost/db"),
            "postgresql://user:pw@localhost/db",
        )

    def test_auto_bootstrap_defaults_to_true_for_sqlite(self):
        self.assertTrue(
            runtime_flags.should_auto_bootstrap_schema(
                "sqlite:///instance/app.db",
                {"APP_ENV": "production"},
            )
        )

    def test_auto_bootstrap_defaults_to_false_for_prod_postgres(self):
        self.assertFalse(
            runtime_flags.should_auto_bootstrap_schema(
                "postgresql://x/y",
                {"APP_ENV": "production"},
            )
        )

    def test_dev_billing_fallback_default(self):
        self.assertTrue(runtime_flags.allow_billing_dev_fallback({"APP_ENV": "development"}))
        self.assertFalse(runtime_flags.allow_billing_dev_fallback({"APP_ENV": "production"}))

if __name__ == "__main__":
    unittest.main()
