"""Shared service helpers for heavy page routes.

Step 5 focuses on maintainability/performance. These helpers keep repeated
filter parsing and KPI assembly out of the giant route modules so future work
can evolve page logic without growing the route files even further.
"""
