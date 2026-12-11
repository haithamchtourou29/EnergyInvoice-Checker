"""
Test runner for unit tests.
"""
import sys
import unittest
from pathlib import Path

# Add 01_backend and 05_tests directories to sys.path
tests_dir = Path(__file__).resolve().parent
backend_dir = tests_dir.parent / "01_backend"
sys.path.insert(0, str(backend_dir))
sys.path.insert(0, str(tests_dir))

UNIT_TEST_MODULES = [
    "test_devis_format",
    "test_regression_suite",
    "test_summary_extractor",
    "test_table_classifier",
    "test_weighted_scorer",
    "test_steg_extractor",
    "test_column_detection",
    "test_steg_layout",
    "test_steg_non_regression",
]

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for mod in UNIT_TEST_MODULES:
        suite.addTests(loader.loadTestsFromName(mod))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
