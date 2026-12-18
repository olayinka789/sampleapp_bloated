"""Update image repository and tag in a Helm values YAML file."""

import sys
from pathlib import Path


def update_image_tag(values_path: Path, repository: str, tag: str) -> None:
    """Update or insert image.repository and image.tag in values_path."""
    lines = values_path.read_text(encoding="utf-8").splitlines()
    updated = False
    for index, line in enumerate(lines):
        if line.startswith("  tag:"):
            lines[index] = f'  tag: "{tag}"'
            updated = True
            break

    if not updated:
        image_index = next(
            (idx for idx, line in enumerate(lines) if line == "image:"),
            None,
        )
        if image_index is None:
            lines.insert(0, "image:")
            image_index = 0
        lines.insert(image_index + 1, f'  repository: "{repository}"')
        lines.insert(image_index + 2, f'  tag: "{tag}"')

    values_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """CLI entrypoint for updating Helm values image tag."""
    if len(sys.argv) != 4:
        msg = "Usage: update_image_tag.py <values_file> <repository> <tag>"
        raise SystemExit(msg)
    update_image_tag(Path(sys.argv[1]), sys.argv[2], sys.argv[3])


if __name__ == "__main__":
    main()
