"""Check rejection of mismatched public checkpoints on a private native observer."""
import argparse
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "asset-exchange/qualification/pearl/native"))
from fee_plan import verify_plan
from private_node import MAGIC, private_node, record, require
from qualify_fee_plan import restore


def check(args):
    network = args.network
    plan, _ = verify_plan(HERE / f"{network}-plan.json", args.commitment, network, args.verifier.resolve(strict=True))
    with ZipFile(HERE / f"{network}-public.zip") as archive:
        blocks = []
        for h in range(1, 5):
            name, = [n for n in archive.namelist() if n.startswith(f"common/{h:03d}-") and n.endswith(".blk")]
            blocks.append((name.rsplit("-", 1)[1][:-4], archive.read(name).hex()))
    with tempfile.TemporaryDirectory(prefix="prl-prefix-") as tmp:
        with private_node(args.pearld.resolve(strict=True), Path(tmp) / "node", network, plan["payout"]) as node:
            require(restore(node, blocks[:2]) == 0, "observer did not start empty")
            mismatched = [blocks[0], (blocks[2][0], blocks[1][1]), *blocks[2:]]
            for case, proposed, message in [
                    ("other-tip", mismatched, "observer prefix differs from the public checkpoint"),
                    ("short-checkpoint", blocks[:1], "observer tip is beyond the archived checkpoint")]:
                try:
                    restore(node, proposed)
                except RuntimeError as err:
                    require(str(err) == message, "unexpected refusal reason")
                else:
                    raise RuntimeError("unexpected restoration of mismatched checkpoint")
                require(node.rpc("getblockcount") == 2 and node.rpc("getbestblockhash") == blocks[1][0],
                        "refusal mutated the observer tip")
                record("checkpoint-prefix-refused", network=network, check=case, height=2, reason=message)
            require(restore(node, blocks) == 2 and node.rpc("getbestblockhash") == blocks[-1][0], "valid prefix did not extend")
            record("partial-prefix-restored", network=network, initial_height=2, final_height=4, tip=blocks[-1][0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", choices=tuple(MAGIC), required=True)
    parser.add_argument("--commitment", required=True)
    parser.add_argument("--pearld", type=Path, required=True)
    parser.add_argument("--verifier", type=Path, required=True)
    check(parser.parse_args())
