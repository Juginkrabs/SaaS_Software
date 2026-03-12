"""Minimal smoke-test runner without external dependencies.

Run locally after installing the project dependencies:
    python run_smoke_tests.py
"""
import unittest


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.discover('tests')
    runner = unittest.TextTestRunner(verbosity=2)
    raise SystemExit(0 if runner.run(suite).wasSuccessful() else 1)
