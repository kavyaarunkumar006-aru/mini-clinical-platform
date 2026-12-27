"""Start the query API, after run_pipeline.py has made the private dataset:

    python run_api.py

Then open http://127.0.0.1:8000/docs
"""
import argparse
from pathlib import Path

import uvicorn

from clinical.api import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--output", default=Path("output"), type=Path, help="folder run_pipeline.py wrote to")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()
    try:
        app = create_app(args.output)
    except FileNotFoundError as error:
        raise SystemExit(f"Error: {error}")
    uvicorn.run(app, host="127.0.0.1", port=args.port)  # this computer only


if __name__ == "__main__":
    main()
