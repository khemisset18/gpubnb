"""The public Electrum server is not trusted: strange answers must never look like a good view. No network needed."""
import hashlib
import json
import struct
import unittest

import swap_engine  # noqa: F401  (sets the import path of the laboratory modules)
from electrum_node import CHECKPOINTS, LONGEST, ElectrumNode, merkle_root, read_transaction
from lab_nodes import Fail, RpcError, Unreachable
from segwit_v0 import dsha, serialize_outputs, serialize_witness_tx

SPK = b"\0\x20" + b"\x11" * 32
KEY = hashlib.sha256(SPK).digest()[::-1].hex()


def make(txid="99" * 32, vout=0, outputs=((1000, SPK),), stack=(b"\1",)):
    raw = serialize_witness_tx(2, [{"txid": txid, "vout": vout, "sequence": 0xFFFFFFFE}], list(outputs), [list(stack)], 0)
    return read_transaction(raw)["txid"], raw


def header(txid, stamp=1_700_000_000):
    """A block that holds this transaction and nothing else."""
    return struct.pack("<i", 2) + b"\7" * 32 + bytes.fromhex(txid)[::-1] + struct.pack("<III", stamp, 0, 0)


class Fake(ElectrumNode):
    def __init__(self, chain="litecoin", tip=120, **answers):
        super().__init__({"chain": chain, "kind": "electrum", "url": "ssl://example.invalid:50002"})
        self.blocks, self.txs, self.past, self.tip = {}, {}, [], tip
        self.answers, self.asked, self.genuine = answers, [], True

    def block(self, height):
        return self.blocks.get(height, header(f"{height:064x}"))

    def ask(self, method, *params):
        self.asked.append(method)
        short = method.rsplit(".", 1)[1]
        if short in self.answers:
            value = self.answers[short]
            if isinstance(value, Exception):
                raise value
            return value(*params) if callable(value) else value
        return {"header": lambda h, *_: self.block(h).hex(),
                "subscribe": lambda: {"height": self.tip, "hex": self.block(self.tip).hex()},
                "get_history": lambda key: self.past if key == KEY else [],
                "get": lambda txid: self.txs[txid].hex(),
                "get_merkle": lambda *_: {"pos": 0, "merkle": []}}[short](*params)

    def add(self, raw, height):
        txid = read_transaction(raw)["txid"]
        self.txs[txid] = raw
        self.past.append({"tx_hash": txid, "height": height})
        if height > 0:
            self.blocks[height] = header(txid)
        return txid


class ElectrumTest(unittest.TestCase):
    def test_a_lock_and_its_spend_are_read_with_the_secret(self):
        node = Fake()
        lock = node.add(make(outputs=((5, b"\x51"), (1000, SPK)))[1], 110)
        spend = node.add(make(lock, 1, ((900, b"\0\x14" + b"\x22" * 20),), (b"\xaa", b"\x17" * 32, b"\1"))[1], 0)
        view = node.scan(SPK, 100)
        self.assertEqual((view["tip"], view["tipHash"]), (120, dsha(node.block(120))[::-1].hex()))
        self.assertEqual(view["outputs"], {(lock, 1): {"value": 1000, "height": 110}})
        self.assertEqual(view["spends"], {(lock, 1): {"txid": spend, "height": None, "pushes": [b"\xaa", b"\x17" * 32, b"\1"]}})

    def test_a_legacy_transaction_is_read_too(self):
        raw = struct.pack("<i", 1) + b"\1" + b"\x99" * 32 + struct.pack("<I", 3) + b"\3\2\x17\x17" + b"\0" * 4 + b"\1" \
            + serialize_outputs([(7, SPK)]) + struct.pack("<I", 5)
        tx = read_transaction(raw)
        self.assertEqual((tx["txid"], tx["vout"]), (dsha(raw)[::-1].hex(), [{"n": 0, "value": 7, "spk": SPK.hex()}]))
        self.assertEqual((tx["vin"][0]["vout"], tx["vin"][0]["scriptSig"]["hex"]), (3, "021717"))

    def test_damaged_bytes_are_no_transaction(self):
        raw = make()[1]
        for bad in (b"", raw[:-1], raw + b"\0", raw[:4] + b"\0\4" + raw[6:], b"\1" * 10):
            with self.assertRaises((ValueError, IndexError, struct.error), msg=bad.hex()):
                read_transaction(bad)

    def test_another_network_is_refused_before_anything_else(self):
        for chain in CHECKPOINTS:
            node = Fake(chain)
            node.genuine = False
            for action in (node.height, node.tip_time, node.fee_rate, lambda n=node: n.scan(SPK, 1), lambda n=node: n.send(b"\1"),
                           lambda n=node: n.coins(SPK), lambda n=node: n.block_hash(5), lambda n=node: n.known("11" * 32),
                           lambda n=node: n.rpc("getrawtransaction", "11" * 32)):
                with self.assertRaisesRegex(Fail, "another network"):
                    action()
            self.assertEqual(set(node.asked), {"blockchain.block.header"})

    def test_bitcoin_and_bitcoin_cash_are_told_apart(self):
        self.assertNotEqual(CHECKPOINTS["bitcoin"][478559], CHECKPOINTS["bitcoin-cash"][478559])

    def test_a_transaction_that_is_not_in_the_block_is_refused(self):
        node = Fake()
        node.add(make()[1], 110)
        node.blocks[110] = header("77" * 32)
        with self.assertRaisesRegex(Fail, "not in the block"):
            node.scan(SPK, 100)

    def test_the_bytes_of_another_transaction_are_refused(self):
        node = Fake()
        txid = node.add(make()[1], 110)
        node.txs[txid] = make(outputs=((9_999, SPK),))[1]
        with self.assertRaisesRegex(Fail, "not the bytes"):
            node.scan(SPK, 100)

    def test_old_and_future_blocks_are_ignored(self):
        node = Fake()
        node.add(make("98" * 32)[1], 99)
        node.add(make("97" * 32)[1], 121)
        self.assertEqual(node.scan(SPK, 100)["outputs"], {})

    def test_a_moving_chain_is_given_up(self):
        turn = iter(range(100))
        node = Fake(subscribe=lambda: {"height": 120, "hex": header(f"{next(turn):064x}").hex()})
        with self.assertRaisesRegex(Unreachable, "keeps moving"):
            node.scan(SPK, 1)

    def test_strange_answers_are_errors_never_an_empty_view(self):
        for answers in ({"get_history": None}, {"get_history": [{}]}, {"get_history": [{"tx_hash": "zz", "height": 1}]},
                        {"get_history": [{"tx_hash": "11" * 32, "height": "110"}]}, {"subscribe": {}}, {"subscribe": {"height": 5, "hex": "00"}},
                        {"subscribe": {"height": -1, "hex": "00" * 80}}, {"get_history": RpcError("no")}, {"subscribe": Unreachable("off")}):
            with self.assertRaises(Fail, msg=str(answers)):
                Fake(**answers).scan(SPK, 1)
        node = Fake(get_merkle={"pos": 0})
        node.add(make()[1], 110)
        with self.assertRaises(Unreachable):
            node.scan(SPK, 1)
        node = Fake()
        node.past = [{"tx_hash": f"{n:064x}", "height": 110} for n in range(LONGEST + 1)]
        with self.assertRaisesRegex(Fail, "too long"):
            node.scan(SPK, 1)

    def test_coins_waiting_are_not_spendable_and_a_false_value_is_refused(self):
        node = Fake()
        txid = node.add(make()[1], 110)
        node.answers["listunspent"] = [{"tx_hash": txid, "tx_pos": 0, "value": 1000, "height": 110},
                                       {"tx_hash": "11" * 32, "tx_pos": 0, "value": 50, "height": 0}]
        self.assertEqual(node.coins(SPK), {"coins": [{"txid": txid, "vout": 0, "value": 1000}], "pending": 50, "height": 120})
        node.answers["listunspent"][0]["value"] = 2000
        with self.assertRaisesRegex(Fail, "not what the server says"):
            node.coins(SPK)
        node.answers["listunspent"][0]["tx_pos"] = 4
        with self.assertRaises(Unreachable):
            node.coins(SPK)

    def test_unknown_is_only_said_when_the_server_says_so(self):
        self.assertFalse(Fake(get=RpcError("No such mempool or blockchain transaction")).known("11" * 32))
        for error in (RpcError("history too large"), Unreachable("off")):
            with self.assertRaises(Fail):
                Fake(get=error).known("11" * 32)

    def test_fee_and_time(self):
        self.assertAlmostEqual(Fake(estimatefee=2e-5, relayfee=1e-5).fee_rate(), 2)
        self.assertAlmostEqual(Fake(estimatefee=-1, relayfee=1e-5).fee_rate(), 1)
        self.assertAlmostEqual(Fake(estimatefee=RpcError("no"), relayfee=1e-5).fee_rate(), 1)
        self.assertEqual(Fake().tip_time(), 1_700_000_000)

    def test_a_merkle_proof(self):
        a, b, c = "aa" * 32, "bb" * 32, "cc" * 32
        left = dsha(bytes.fromhex(a) + bytes.fromhex(b))
        root = dsha(left + dsha(bytes.fromhex(c) * 2))
        self.assertEqual(merkle_root(b, 1, [a, dsha(bytes.fromhex(c) * 2)[::-1].hex()]), root)
        self.assertNotEqual(merkle_root(b, 0, [a, dsha(bytes.fromhex(c) * 2)[::-1].hex()]), root)
        with self.assertRaises(ValueError):
            merkle_root(b, 4, [a])

    def test_only_an_encrypted_address_and_one_harmless_question(self):
        for url in ("tcp://example.invalid:1", "https://example.invalid"):
            with self.assertRaises(Fail):
                ElectrumNode({"chain": "litecoin", "kind": "electrum", "url": url})
        with self.assertRaises(RpcError):
            Fake().rpc("sendrawtransaction", "00")

    def test_the_wire(self):
        class Wire:
            def __init__(self, *lines):
                self.lines, self.sent = list(lines), []

            def write(self, raw):
                self.sent.append(json.loads(raw))

            def flush(self):
                pass

            def readline(self, _most):
                return self.lines.pop(0) if self.lines else b""

            def close(self):
                pass
        node = ElectrumNode({"chain": "litecoin", "kind": "electrum", "url": "ssl://example.invalid:50002"})
        node.wire = node.file = Wire(b'{"method":"news","params":[]}\n', b'{"id":1,"result":7}\n')
        self.assertEqual(node.ask("x"), 7)
        for line, error in ((b'{"id":%d,"error":{"message":"server busy"}}\n', Unreachable), (b'{"id":%d,"error":{"message":"bad"}}\n', RpcError)):
            node.wire = node.file = Wire(line % (node.count + 1))
            with self.assertRaises(error):
                node.ask("x")


if __name__ == "__main__":
    unittest.main()
