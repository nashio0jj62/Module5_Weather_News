"""Package the project from an explicit file list. No network or upload."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
NAME = "Module 5 - Build a Multi-Agent Weather & News Application_PT1_Adekhan_Demenov.zip"
FILES = (
    "app.py", "agents/__init__.py", "agents/client.py", "agents/router.py",
    "mcp_config/__init__.py", "mcp_config/news_server.py", "mcp_config/weather_server.py",
    "mcp_config/services.py", "mcp_config/publisher_feeds.py", "requirements.txt", "README.md", "video_link.txt",
    "smoke_live.py", "tests/__init__.py", "tests/test_app.py", "tests/test_publishers.py", "build_zip.py",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", action="store_true", help="Build a preview without a video URL")
    args = parser.parse_args()
    if not args.draft:
        link = (ROOT / "video_link.txt").read_text(encoding="utf-8-sig").strip()
        url = urlsplit(link)
        if url.scheme not in {"http", "https"} or not url.hostname or any(c.isspace() for c in link):
            parser.error("Put one public video URL in video_link.txt before building the submission ZIP.")

    folder = ROOT / ("draft" if args.draft else "dist")
    folder.mkdir(exist_ok=True)
    target = folder / NAME
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for path in FILES:
            archive.write(ROOT / path, path)
    with ZipFile(target) as archive:
        if bad_file := archive.testzip():
            raise SystemExit(f"ZIP integrity check failed for {bad_file}")
    print(target)
    if args.draft:
        print("DRAFT ONLY. Add the public video URL and rebuild without --draft.")
    else:
        print("Check that the video plays in a signed-out browser before uploading.")


if __name__ == "__main__":
    main()
