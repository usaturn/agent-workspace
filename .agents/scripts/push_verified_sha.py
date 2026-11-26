"""指定した commit を origin の branch に push する。"""

import argparse
import re
import subprocess


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, help="push する checkout のパス")
    parser.add_argument("--sha", required=True, help="検証済みの commit SHA")
    parser.add_argument("--branch", required=True, help="送信先の branch 名")
    args = parser.parse_args()

    if not args.checkout:
        parser.error("--checkout に作業先のパスを指定してください")
    # 全ゼロの OID を送ると Git は branch を削除する。
    if re.fullmatch(r"[0-9a-fA-F]{40}", args.sha) is None or args.sha == "0" * 40:
        parser.error("--sha に全ゼロ以外の 40 桁の commit SHA を指定してください")

    ref = f"refs/heads/{args.branch}"
    if subprocess.run(["git", "check-ref-format", ref], check=False).returncode != 0:
        parser.error("--branch に有効な branch 名を指定してください")
    return subprocess.run(["git", "-C", args.checkout, "push", "origin", f"{args.sha}:{ref}"], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
