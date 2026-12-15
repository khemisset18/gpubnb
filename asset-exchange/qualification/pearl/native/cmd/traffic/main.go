// One-use Simnet signer for ordinary payments that spend a new laboratory
// coinbase. The key never leaves the process and is unrelated to the contract.
package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"os"

	"github.com/pearl-research-labs/pearl/node/btcec"
	"github.com/pearl-research-labs/pearl/node/btcec/schnorr"
	"github.com/pearl-research-labs/pearl/node/btcutil"
	"github.com/pearl-research-labs/pearl/node/chaincfg"
	"github.com/pearl-research-labs/pearl/node/chaincfg/chainhash"
	"github.com/pearl-research-labs/pearl/node/txscript"
	"github.com/pearl-research-labs/pearl/node/wire"
)

const (
	paymentCount = 69
	shardValue   = 3_000_000
	splitFee     = 5_000
	outputCount  = 1_920
)

type source struct {
	Network string
	Txid    string
	Value   int64
	Script  string
}

type payment struct {
	Txid string
	Raw  string
	Fee  int64
}

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}

func send(v any) {
	if err := json.NewEncoder(os.Stdout).Encode(v); err != nil {
		panic(err)
	}
}

func sign(tx *wire.MsgTx, key *btcec.PrivateKey, script []byte, value, fee int64) payment {
	prev := txscript.NewCannedPrevOutputFetcher(script, value)
	hashes := txscript.NewTxSigHashes(tx, prev)
	tx.TxIn[0].SetWitness(must(txscript.TaprootWitnessSignature(
		tx, hashes, 0, value, script, txscript.SigHashAll, key,
	)))
	vm := must(txscript.NewEngine(script, tx, 0, txscript.StandardVerifyFlags, nil, hashes, value, prev))
	if err := vm.Execute(); err != nil {
		panic(err)
	}
	var raw bytes.Buffer
	if err := tx.Serialize(&raw); err != nil {
		panic(err)
	}
	return payment{Txid: tx.TxHash().String(), Raw: hex.EncodeToString(raw.Bytes()), Fee: fee}
}

func main() {
	key := must(btcec.NewPrivateKey())
	tapKey := txscript.ComputeTaprootKeyNoScript(key.PubKey())
	script := must(txscript.PayToTaprootScript(tapKey))
	payout := must(btcutil.NewAddressTaproot(schnorr.SerializePubKey(tapKey), &chaincfg.SimNetParams))
	send(map[string]string{"payout": payout.EncodeAddress(), "script": hex.EncodeToString(script)})

	var coin source
	decoder := json.NewDecoder(os.Stdin)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&coin); err != nil {
		panic(err)
	}
	if coin.Network != "simnet" || coin.Script != hex.EncodeToString(script) || len(coin.Txid) != 64 ||
		coin.Value < paymentCount*shardValue+splitFee+1_000 {
		panic("expected a funded Simnet laboratory coinbase")
	}
	outpoint := wire.OutPoint{Hash: *must(chainhash.NewHashFromStr(coin.Txid)), Index: 0}
	split := wire.NewMsgTx(2)
	split.AddTxIn(wire.NewTxIn(&outpoint, nil, nil))
	for i := 0; i < paymentCount; i++ {
		split.AddTxOut(wire.NewTxOut(shardValue, script))
	}
	split.AddTxOut(wire.NewTxOut(coin.Value-paymentCount*shardValue-splitFee, script))
	partition := sign(split, key, script, coin.Value, splitFee)
	children := make([]payment, 0, paymentCount)
	for i := 0; i < paymentCount; i++ {
		prev := wire.OutPoint{Hash: split.TxHash(), Index: uint32(i)}
		tx := wire.NewMsgTx(2)
		tx.AddTxIn(wire.NewTxIn(&prev, nil, nil))
		fee := int64(1_500_000 + 1_000*i)
		left := int64(shardValue) - fee
		value := left / outputCount
		for j := 0; j < outputCount-1; j++ {
			tx.AddTxOut(wire.NewTxOut(value, script))
		}
		tx.AddTxOut(wire.NewTxOut(left-(outputCount-1)*value, script))
		children = append(children, sign(tx, key, script, shardValue, fee))
	}
	send(map[string]any{"split": partition, "traffic": children})
}
