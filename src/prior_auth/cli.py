"""Command line: `prior-auth cases/` reviews a case folder; `prior-auth-ui` opens the Streamlit page."""
import argparse
import subprocess
import sys
from pathlib import Path

from . import config
from .documents import list_pdfs
from .pipeline import review_case


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="prior-auth", description="Review a prior authorization case folder of PDFs.")
    parser.add_argument("case_dir", type=Path, help="folder holding the case PDFs")
    parser.add_argument("-o", "--out", type=Path, default=Path("output"), help="where to write the JSON (default: output/)")
    args = parser.parse_args(argv)
    config.load_dotenv()
    if not args.case_dir.is_dir() or not (pdfs := list_pdfs(args.case_dir)):
        sys.exit(f"No PDFs found in {args.case_dir}")
    result = review_case(pdfs)
    result.save(args.out)
    if result.evidence["error"]:
        print(f"warning: {result.evidence['error']}", file=sys.stderr)
    print(result.output_json(), end="")


def ui() -> None:
    page = Path(__file__).with_name("streamlit_app.py")
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(page), *sys.argv[1:]]))
