"""python -m tools.herdr_pr_review の入口。~/bin/herdr-pr-review のラッパーから呼ばれる。"""

from tools.herdr_pr_review.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
