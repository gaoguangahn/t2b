"""在 Windows x64 上构建包含桥接程序的 Skill 发布包。"""
import argparse
from pathlib import Path
import platform
import shutil

import PyInstaller.__main__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", help="写入发布包的默认探索服务根地址")
    args = parser.parse_args()
    if platform.system() != "Windows" or platform.machine().lower() not in {"amd64", "x86_64"}:
        parser.error("请在 Windows x64 上构建此发布包")
    if args.server:
        from explore import service_endpoints

        service_endpoints(args.server)

    source = Path(__file__).resolve().parent
    repo = source.parents[1]
    skill_source = repo / "skills" / "mobile-case-script"
    release = repo / "dist" / "mobile-case-script"
    binary_dir = release / "bin"
    build = repo / "build" / "device-bridge"
    # PyInstaller 会替换同名构建产物，限定输出仍在仓库目录。
    for path in (binary_dir / "atest-bridge", build):
        if not path.resolve().is_relative_to(repo):
            raise ValueError(f"构建路径超出项目目录：{path}")
    build.mkdir(parents=True, exist_ok=True)
    PyInstaller.__main__.run([
        "--name", "atest-bridge", "--onedir", "--noconfirm",
        "--distpath", str(binary_dir), "--workpath", str(build),
        "--specpath", str(build),
        "--collect-all", "adbutils", "--collect-data", "uiautomator2",
        str(source / "explore.py"),
    ])
    if args.server:
        (binary_dir / "atest-bridge" / "server.txt").write_text(args.server + "\n", encoding="utf-8")
    shutil.copy2(skill_source / "SKILL.md", release / "SKILL.md")
    shutil.copytree(skill_source / "references", release / "references", dirs_exist_ok=True)
    print(release)


if __name__ == "__main__":
    main()
