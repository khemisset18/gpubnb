"""A local receipt fixture, using the existing Python Keeper with no nodes.
Everything is synthetic and deleted when the subprocess exits.
"""
import json
import os
from pathlib import Path
import sys
import tempfile

os.environ["GPUBNB_NETWORKS"] = "lab"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from watching import Keeper, digest  # noqa: E402
from common import write_json  # noqa: E402

NAME = "ab" * 16 + "-bob"
PACKAGE = {"terms": {"long": "dogecoin", "short": "litecoin"}, "test": "synthetic"}

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        keepers = []
        for i in range(2):
            folder = root / str(i)
            folder.mkdir(mode=0o700)
            keeper = Keeper(folder)
            swap_folder = folder / NAME
            swap_folder.mkdir(mode=0o700)
            write_json(swap_folder / "package.json", PACKAGE)
            keeper.looked(NAME, PACKAGE, None)
            keepers.append((keeper, swap_folder))
        print(json.dumps({"identities": [k.public for k, _ in keepers], "hash": digest(PACKAGE)}), flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            keeper, folder = keepers[request["guardian"]]
            question = request["question"]
            assert question["op"] == "guard-state" and question["id"] == NAME
            print(json.dumps({"receipt": keeper.receipt(NAME, folder, question["nonce"])}), flush=True)
