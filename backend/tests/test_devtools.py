import pytest

from app.system.devtools import REFUSED_EXIT_CODE, run


@pytest.mark.parametrize(
    "environ",
    [
        {"RESEARCHMAP_ENV": "production"},
        {"RESEARCHMAP_ENV": "Production "},
        {"RESEARCHMAP_ENV": "staging"},
        {},
    ],
    ids=["production", "production-mixed-case", "unknown", "unset"],
)
@pytest.mark.parametrize("argv", [["reset", "--confirm"], ["seed"]], ids=["reset", "seed"])
def test_destructive_and_seed_commands_refuse_outside_declared_development(
    environ: dict[str, str],
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(argv, environ) == REFUSED_EXIT_CODE
    assert "RESEARCHMAP_ENV" in capsys.readouterr().err


def test_reset_requires_explicit_confirmation_in_development(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["reset"], {"RESEARCHMAP_ENV": "development"}) == REFUSED_EXIT_CODE
    assert "--confirm" in capsys.readouterr().err
