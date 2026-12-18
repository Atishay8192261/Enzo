"""Invites to the hosted demo and each visitor's own folders (ADR 0103)."""

import shutil
import stat
from pathlib import Path

import pytest

from enzo.accounts.vault import read_key_file
from enzo.demo import invites
from enzo.gateway.firstrun import finished_at
from tests.fakes import fake_key


def test_an_invite_gets_its_own_link_port_and_folders(tmp_path: Path) -> None:
    first = invites.create(tmp_path, "ada")
    second = invites.create(tmp_path, "grace")
    assert first.port == invites.FIRST_PORT
    assert second.port == invites.FIRST_PORT + 1
    assert first.token != second.token
    assert len(first.token) >= 32
    assert invites.find(tmp_path, first.token) == first
    assert invites.find(tmp_path, "not-a-token") is None
    assert invites.find(tmp_path, None) is None
    # The link tokens are readable by the demo's own user only.
    assert stat.S_IMODE((tmp_path / invites.INVITES).stat().st_mode) == 0o600
    home = invites.folder(tmp_path, "ada")
    # Setup is done (the demo's key is the model account) and accounts stay encrypted.
    assert finished_at(home / "config") is not None
    assert read_key_file(home / "config") is not None
    assert invites.token_of(tmp_path, "ada")
    # One search model for everyone.
    assert (home / "data" / "models").resolve() == (tmp_path / "models").resolve()


@pytest.mark.parametrize("name", ["", "Ada", "../x", "a b", "-x", "a" * 33])
def test_a_name_that_is_not_a_folder_name_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(invites.InviteError, match="can't be an invite name"):
        invites.create(tmp_path, name)
    assert invites.load(tmp_path) == {}


def test_a_name_is_invited_once(tmp_path: Path) -> None:
    invites.create(tmp_path, "ada")
    with pytest.raises(invites.InviteError, match="invited already"):
        invites.create(tmp_path, "ada")


def test_a_removed_invite_frees_its_port(tmp_path: Path) -> None:
    invites.create(tmp_path, "ada")
    invites.create(tmp_path, "grace")
    invites.remove(tmp_path, "ada")
    assert list(invites.load(tmp_path)) == ["grace"]
    assert invites.create(tmp_path, "linus").port == invites.FIRST_PORT
    with pytest.raises(invites.InviteError, match="No invite called ada"):
        invites.remove(tmp_path, "ada")


def test_a_visitor_gets_the_model_key_and_nothing_else_of_the_machine(tmp_path: Path) -> None:
    invite = invites.create(tmp_path, "ada")
    here = {
        "PATH": "/usr/bin",
        "ANTHROPIC_API_KEY": fake_key("demo"),
        "ENZO_API_TOKEN": "the-machine's-own",
        "ENZO_VAULT_KEY": "the-machine's-own",
        "ENZO_DATABASE_URL": "postgresql://elsewhere",
        "AWS_SECRET_ACCESS_KEY": "not-theirs",
    }
    env = invites.environment(tmp_path, invite, here)
    assert env["ANTHROPIC_API_KEY"] == fake_key("demo")
    assert env["PATH"] == "/usr/bin"
    for kept_out in (
        "ENZO_API_TOKEN",
        "ENZO_VAULT_KEY",
        "ENZO_DATABASE_URL",
        "AWS_SECRET_ACCESS_KEY",
    ):
        assert kept_out not in env
    home = invites.folder(tmp_path, "ada")
    assert env["ENZO_DATA_DIR"] == str(home / "data")
    assert env["ENZO_WORKSPACE_DIR"] == str(home / "workspace")
    assert env["ENZO_PORT"] == str(invite.port)
    assert env["ENZO_HOST"] == "127.0.0.1"
    assert env["ENZO_DEMO"] == "1"
    assert env["ENZO_USE_ENV_KEYS"] == "1"


@pytest.mark.parametrize("token", ["", "short", "é" * 32, "a" * 31 + "/", "a" * 33])
def test_a_token_not_shaped_like_a_link_token_matches_nothing(tmp_path: Path, token: str) -> None:
    invites.create(tmp_path, "ada")
    assert invites.find(tmp_path, token) is None


def test_a_name_whose_old_folders_are_not_deleted_yet_is_not_invited(tmp_path: Path) -> None:
    """A new invite must not open the last visitor's chats: the folders go first (the door
    deletes them on its next sweep)."""
    invites.create(tmp_path, "ada")
    invites.remove(tmp_path, "ada")
    with pytest.raises(invites.InviteError, match="still"):
        invites.create(tmp_path, "ada")
    shutil.rmtree(invites.folder(tmp_path, "ada"))
    assert invites.create(tmp_path, "ada").name == "ada"


def test_a_visitor_gets_few_small_helpers(tmp_path: Path) -> None:
    env = invites.environment(tmp_path, invites.create(tmp_path, "ada"), {})
    assert int(env["ENZO_HELPERS_MAX"]) <= 2
    assert int(env["ENZO_HELPER_TOKENS"]) <= 200_000
