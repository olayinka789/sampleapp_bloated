"""Create and optionally auto-merge a GitOps pull request for image tag updates."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from update_image_tag import update_image_tag  # noqa: E402


def run_cmd(args: list[str], capture: bool = False) -> str:
    """Run a command and raise CalledProcessError on failure."""
    result = subprocess.run(
        args,
        check=True,
        text=True,
        capture_output=capture,
    )
    return result.stdout.strip() if capture else ""


def configure_git_bot() -> None:
    """Configure git author identity for automated GitOps commits."""
    run_cmd(["git", "config", "user.name", "github-actions[bot]"])
    run_cmd(
        [
            "git",
            "config",
            "user.email",
            "41898282+github-actions[bot]@users.noreply.github.com",
        ]
    )


def wait_for_merge(pr_url: str, max_attempts: int = 60) -> None:
    """Poll GitHub until the pull request is merged."""
    for attempt in range(1, max_attempts + 1):
        raw = run_cmd(
            ["gh", "pr", "view", pr_url, "--json", "mergedAt"],
            capture=True,
        )
        merged_at = json.loads(raw).get("mergedAt")
        if merged_at:
            print(f"Pull request merged: {pr_url}")
            return
        print(f"Waiting for pull request to merge... ({attempt}/{max_attempts})")
        time.sleep(10)
    raise SystemExit(f"Timed out waiting for pull request merge: {pr_url}")


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--values-file", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--commit-message", required=True)
    parser.add_argument("--pr-title", required=True)
    parser.add_argument("--pr-body", required=True)
    parser.add_argument("--base", default="main")
    parser.add_argument("--auto-merge", action="store_true")
    return parser.parse_args()


def main() -> None:
    """Update values file, push GitOps branch, open and optionally merge PR."""
    args = parse_args()
    values_path = Path(args.values_file)

    run_cmd(["git", "fetch", "origin", args.base])
    run_cmd(["git", "checkout", "-B", args.branch, f"origin/{args.base}"])

    update_image_tag(values_path, args.repository, args.tag)
    diff = subprocess.run(
        ["git", "diff", "--quiet", "--", str(values_path)],
        check=False,
    )
    if diff.returncode == 0:
        print(f"No changes in {values_path}; skipping pull request.")
        return

    configure_git_bot()
    run_cmd(["git", "add", str(values_path)])
    run_cmd(["git", "commit", "-m", args.commit_message])
    run_cmd(["git", "push", "--force-with-lease", "origin", args.branch])

    pr_url = run_cmd(
        [
            "gh",
            "pr",
            "create",
            "--base",
            args.base,
            "--head",
            args.branch,
            "--title",
            args.pr_title,
            "--body",
            args.pr_body,
        ],
        capture=True,
    )
    print(f"Created PR: {pr_url}")

    if args.auto_merge:
        run_cmd(["gh", "pr", "merge", pr_url, "--squash", "--delete-branch"])
        wait_for_merge(pr_url)


if __name__ == "__main__":
    main()
