"""Build a source-only release; never include documents, environments, or keys."""

import argparse
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = {
    "app",
    "scripts",
    "tests",
    "sample_docs",
    "benchmarks",
    "deployment",
    "supabase",
    ".github",
}
FILES = {
    "Dockerfile",
    "compose.yaml",
    "pyproject.toml",
    "uv.lock",
    "requirements.lock",
    ".gitignore",
    ".dockerignore",
    ".env.example",
}
EXCLUDED = {
    "__pycache__",
    ".temp",
    ".branches",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "secrets",
    ".git",
    ".venv",
}


def release_files(root=ROOT):
    candidates = []
    for top in root.iterdir():
        if top.is_dir() and not top.is_symlink() and top.name in DIRECTORIES:
            candidates.extend(top.rglob("*"))
        elif top.is_file():
            candidates.append(top)
    for path in sorted(candidates):
        relative = path.relative_to(root)
        if any(part in EXCLUDED for part in relative.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if relative.parts[0] not in DIRECTORIES and not (
            len(relative.parts) == 1 and (path.name in FILES or path.suffix == ".md")
        ):
            continue
        if path.name.startswith(".env") and path.name != ".env.example":
            continue
        if path.suffix in {".pem", ".key", ".pyc", ".pyo"}:
            continue
        if (
            path.suffix
            in {".py", ".js", ".html", ".md", ".yaml", ".yml", ".json", ".toml", ".sql"}
            or path.name == ".env.example"
        ):
            text = path.read_text()
            if re.search(
                r"(?:sk-[A-Za-z0-9_-]{18,}|sb_secret_[A-Za-z0-9_-]{15,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)",
                text,
            ):
                raise ValueError(
                    f"Possible private credential in {relative}; release blocked"
                )
        yield path


def package(output, root=ROOT):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    files = [path for path in release_files(root) if path.resolve() != output]
    with tarfile.open(output, "w:gz") as archive:
        for path in files:
            archive.add(path, arcname=str(path.relative_to(root)), recursive=False)
    return len(files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="data/runtime/doc-ai-release.tar.gz")
    options = parser.parse_args()
    print(f"Packaged {package(options.output)} source files into {options.output}")
