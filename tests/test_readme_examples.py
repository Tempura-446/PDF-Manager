# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The README's examples for the command line are commands ZPDF knows, with options it has."""

import re
import shlex
from pathlib import Path

import pytest

from pdfmanager import cli

README = Path(__file__).resolve().parent.parent / "README.md"
EXAMPLES = [line for block in re.findall(r"```bash\n(.*?)```", README.read_text(encoding="utf-8"), re.S)
            for line in block.splitlines() if re.match(r"(zpdf|pdfm) ", line)]


def test_there_are_examples():
    assert len(EXAMPLES) > 5


@pytest.mark.parametrize("line", EXAMPLES)
def test_the_example_is_a_real_command(line):
    cli.parse_args(shlex.split(line, comments=True)[1:])
