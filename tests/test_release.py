import tarfile

import pytest

from scripts.package_release import package


def test_release_excludes_documents_private_environments_keys_and_symlinks(tmp_path):
    for name in [
        "app/main.py",
        "app/.env",
        "deployment/oracle/.env",
        "deployment/oracle/.env.example",
        "data/private.pdf",
        "deployment/oracle/server.pem",
        "supabase/.temp/token",
        ".github/workflows/ci.yml",
    ]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture")
    (tmp_path / "app" / "linked-secret").symlink_to(tmp_path / "data/private.pdf")
    output = tmp_path / "release.tar.gz"
    package(output, tmp_path)
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == {
            "app/main.py",
            "deployment/oracle/.env.example",
            ".github/workflows/ci.yml",
        }


def test_release_refuses_private_key_material_in_source(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "unsafe.py").write_text(
        "credential = " + repr("sk-" + "a" * 24)
    )
    with pytest.raises(ValueError, match="Possible private credential"):
        package(tmp_path / "release.tar.gz", tmp_path)
