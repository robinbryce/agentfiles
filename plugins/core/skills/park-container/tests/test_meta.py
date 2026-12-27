"""Guards against test-harness mistakes that make a suite silently green."""
import importlib
import pkgutil
import unittest

import tests
from .base import ParkCase

RESERVED = {"run", "id", "debug", "countTestCases", "defaultTestResult", "shortDescription", "subTest",
            "skipTest", "addCleanup", "doCleanups", "enterContext"}


class HarnessTests(unittest.TestCase):
    def _load(self):
        for m in pkgutil.iter_modules(tests.__path__):
            importlib.import_module(f"tests.{m.name}")

    def test_no_test_class_shadows_testcase_methods(self):
        self._load()

        def subclasses(c):
            for s in c.__subclasses__():
                yield s
                yield from subclasses(s)
        for cls in subclasses(unittest.TestCase):
            if not cls.__module__.startswith("tests."):
                continue
            for name in RESERVED:
                with self.subTest(cls=cls.__name__, name=name):
                    self.assertIs(getattr(cls, name), getattr(unittest.TestCase, name))

    def test_every_parkcase_subclass_has_tests(self):
        self._load()
        for cls in ParkCase.__subclasses__():
            with self.subTest(cls=cls.__name__):
                self.assertTrue(any(n.startswith("test") for n in dir(cls)), cls.__name__)
