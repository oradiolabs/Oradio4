#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 10, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       The check files in tests/real_oradio/: loaded as modules, one check class per file,
    one check object per file for a run, and the starting points (check_<subject>) the catalogue
    points to.
"""

import importlib.util
import sys
from collections.abc import Callable
from functools import cache
from typing import Any

from oradiotest.real_oradio.check import Check
from oradiotest.real_oradio.config import REPO
from oradiotest.real_oradio.context import RunContext

CHECKS = REPO / "tests" / "real_oradio"


@cache
def modules() -> dict:
    """Every file in tests/real_oradio/ as a module (name: oradiotest_checks.<file>), loaded once,
    on first use: an error in one check file then stops the run, not every import of this package."""
    result = {}
    for path in sorted(CHECKS.glob("*.py")):
        if path.name.startswith("_"):
            continue
        name = f"oradiotest_checks.{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None, path
        module_ = importlib.util.module_from_spec(spec)
        sys.modules[name] = module_
        spec.loader.exec_module(module_)
        result[path.stem] = module_
    return result


def module(name: str):
    """A check file from tests/real_oradio/, for example module("volume")."""
    return modules()[name]


def check_class(m) -> type:
    """The check class of a check file: defined there and inheriting from Check. A file may also
    hold helper classes (such as KnobWatch in volume.py); those do not inherit from Check."""
    classes = [k for k in vars(m).values()
               if isinstance(k, type) and k.__module__ == m.__name__ and issubclass(k, Check)]
    if len(classes) != 1:
        raise TypeError(f"{m.__file__}: {len(classes)} klassen die van Check erven, verwacht 1")
    return classes[0]


# Any in the two functions below: every class is a subclass of Check that is found at runtime, and
# its own methods (check_usb_read_test, volume_follows, ...) are not known to mypy.
def check_classes() -> dict[str, Any]:
    """Per check file (name without .py) its check class."""
    return {name: check_class(m) for name, m in modules().items()}


def check_objects(ctx: RunContext) -> dict[str, Any]:
    """Per check file its check object, with ctx as the context of the run."""
    return {name: klass(ctx) for name, klass in check_classes().items()}


def entry_points(objects: dict[str, Check]) -> dict[str, Callable[[], None]]:
    """The starting points of the checks, check_<subject> -> the method of its object. A name in
    two check files is an error: the catalogue names a starting point by its method name."""
    found: dict[str, Callable[[], None]] = {}
    owner: dict[str, str] = {}
    for subject, obj in objects.items():
        for name in dir(type(obj)):
            if name.startswith("check_") and callable(getattr(type(obj), name)):
                if name in found:
                    raise TypeError(f"{name} staat in tests/real_oradio/{owner[name]}.py en {subject}.py")
                found[name], owner[name] = getattr(obj, name), subject
    return found
