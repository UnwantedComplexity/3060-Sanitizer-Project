"""Keep the instrumentation gate scoped to compiler-generated C and C++ code."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from runner import instrumentation


class InstrumentationTest(unittest.TestCase):
    def test_assembler_is_reported_separately_from_c_compilation(self):
        with TemporaryDirectory() as directory:
            log = Path(directory) / "build.log"
            log.write_text(
                "[1/3] /usr/bin/clang-23 -fsanitize=undefined -o core.o -c core.c\n"
                "[2/3] /usr/bin/clang-23 -o vector.o -c vector.S\n"
                "[3/3] /usr/bin/clang-23 -fsanitize=undefined -o test core.o vector.o\n"
            )
            observed = instrumentation(log, "ubsan")
            self.assertTrue(observed["verified"])
            self.assertEqual(observed["assembly_commands"], 1)
            self.assertEqual(observed["matching_compile_commands"], 1)
            with log.open("a") as stream:
                stream.write("[4/4] /usr/bin/clang-23 -x c -o helper.o -c helper.S\n")
            self.assertFalse(instrumentation(log, "ubsan")["verified"])
