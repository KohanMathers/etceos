from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from etceos import CommandError, Eos

HOST = os.environ.get("ETCEOS_NOMAD_HOST")

pytestmark = [
    pytest.mark.nomad,
    pytest.mark.skipif(not HOST, reason="set ETCEOS_NOMAD_HOST to run live ETCnomad tests"),
]


@pytest.fixture(scope="module")
def nomad() -> Iterator[Eos]:
    assert HOST
    with Eos(HOST) as e:
        yield e


def test_handshake(nomad: Eos) -> None:
    assert nomad.version is not None and nomad.version >= (3, 1)
    assert nomad.user not in (None, -1)
    assert nomad.ping() < 1.0


def test_reads_parse(nomad: Eos) -> None:
    for collection in (
        nomad.cuelists,
        nomad.groups,
        nomad.macros,
        nomad.subs,
        nomad.presets,
        nomad.fx,
        nomad.curves,
        nomad.snapshots,
        nomad.magic_sheets,
        nomad.pixmaps,
        nomad.palettes.intensity,
        nomad.palettes.focus,
        nomad.palettes.color,
        nomad.palettes.beam,
    ):
        collection.all()
    nomad.patch.all()
    for cl in nomad.cuelists.all():
        nomad.cues.list(int(float(cl.number)))


def test_command_echo_and_error(nomad: Eos) -> None:
    assert nomad.chan(1).enter().cmdline
    with pytest.raises(CommandError):
        nomad.group(9999).at(50).enter()
