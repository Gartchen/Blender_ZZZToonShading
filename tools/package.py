"""Build the installable ZIP from reviewed Git files. Run with Python 3.10+."""

import argparse
import ast
import hashlib
from pathlib import Path
import subprocess
import zipfile


def _verify_relative_imports(root: Path, names: list[str]):
    modules = {
        Path(n).relative_to("zzz_toon").stem
        for n in names
        if len(Path(n).relative_to("zzz_toon").parts) == 1 and n.endswith(".py")
    }
    init_symbols = set()
    init_tree = ast.parse(
        (root / "zzz_toon/__init__.py").read_text(encoding="utf8"),
        filename="zzz_toon/__init__.py",
    )
    for node in init_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            init_symbols.add(node.name)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    init_symbols.add(tgt.id)
    missing = []
    for name in names:
        if not name.endswith(".py"):
            continue
        src = (root / name).read_text(encoding="utf8")
        tree = ast.parse(src, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module:
                    top = node.module.split(".", 1)[0]
                    if top not in modules:
                        missing.append(f"{name} -> .{top}")
                else:
                    for alias in node.names:
                        if alias.name not in modules and alias.name not in init_symbols:
                            missing.append(f"{name} -> .{alias.name}")
    if missing:
        raise SystemExit(
            "Packaged add-on has unresolved relative import(s): "
            + ", ".join(sorted(set(missing)))
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    untracked_raw = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "--", "zzz_toon"],
        cwd=root,
    )
    untracked_code = sorted(
        raw.decode("utf8")
        for raw in untracked_raw.split(b"\0")
        if raw and raw.decode("utf8").endswith((".py", ".toml"))
    )
    if untracked_code:
        raise SystemExit(
            "Untracked add-on file(s) would be omitted from package (run git add first): "
            + ", ".join(untracked_code)
        )
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "zzz_toon"], cwd=root
    )
    names = sorted(raw.decode("utf8") for raw in files.split(b"\0") if raw)
    for required in ("zzz_toon/__init__.py", "zzz_toon/blender_manifest.toml"):
        if required not in names:
            raise SystemExit(f"Missing required tracked add-on file: {required}")
    # Game meshes can also be serialized as JSON. Only the reviewed preset
    # directories belong in a public build, irrespective of filename suffix.
    roles = {"Remielle", "Velina", "Vivian"}
    globals_ = {
        "blender_manifest.toml",
        "preview_data/index.json",
        "wardrobe_data/page.json",
        "wardrobe_data/slots.json",
        "wardrobe_data/studio-tile.png",
    }
    presets = {
        "geometry.json",
        "render_look.json",
        "dynamics.json",
        "face_outline.json",
        "attachments.json",
    }
    for name in names:
        path = Path(name).relative_to("zzz_toon")
        parts = path.parts
        allowed = (
            len(parts) == 1 and path.suffix == ".py"
        ) or path.as_posix() in globals_
        if len(parts) >= 3 and parts[1] in roles:
            allowed |= parts[0] == "preview_data" and parts[2:] == ("preview.json",)
            allowed |= (
                parts[0] == "wardrobe_data" and len(parts) == 3 and parts[2] in presets
            )
            allowed |= (
                parts[0] == "wardrobe_data"
                and len(parts) == 4
                and parts[2] == "Materials"
                and path.suffix == ".json"
                and path.stem.startswith("MAT_")
            )
        if not allowed or (root / name).is_symlink():
            raise SystemExit("Review unexpected add-on file: " + name)
    _verify_relative_imports(root, names)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.output, "w") as archive:
        for name in names:
            data = (root / name).read_bytes()
            if name.endswith((".json", ".py", ".toml")):
                data = data.replace(b"\r\n", b"\n")
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    print(hashlib.sha256(args.output.read_bytes()).hexdigest(), args.output.name)


if __name__ == "__main__":
    main()
