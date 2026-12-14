# ForgetMe: see what an AI app did with your data, and prove it forgot you

People upload files to AI apps every day and have no idea what happens next. Was my file used to train the model? For how long is it kept? When I press delete, is it really gone, or does the model still remember it?

ForgetMe is a privacy layer for an AI app that answers those questions with evidence:

- **Consent per purpose, with an end date.** A user allows "search my files", "train the shared model" and "usage statistics" separately, each for a set number of days. Every read of user data is checked against that, and blocked uses are logged too.
- **A tamper-evident ledger.** Every upload, use, training run, search, expiry and deletion is written to an append-only, hash-chained log with Merkle proofs. It stores salted hashes and counts, never file contents, so it can outlive the data it describes. Editing or deleting any past event is detected.
- **A per-user report.** How many files you uploaded, which purposes used them, how many times, first and last use, what was deleted from where, what is still held, why, and until when. It also flags personal data found in uploads (emails, phone numbers, PAN, Aadhaar and card numbers, checked with Verhoeff and Luhn checksums).
- **Real deletion, including from the model.** Deleting a file is not enough, because a model trained on it can still give it away. ForgetMe trains the shared model with SISA (sharded, isolated, aggregated) training, so forgetting a user only retrains the one shard that saw their data, and the result is bit-for-bit the model you'd get by retraining without them.
- **Proof.** After a deletion it runs checks (nothing left in storage, index or model; searching with the deleted text finds nothing; a membership attack can no longer pick the user out; the ledger verifies) and issues a signed certificate.

## Try it: a privacy control center for your data

The website (`web/`) is a Mac-style dashboard of widgets. Load the sample files (made-up personal details included) or upload your own, then:

1. **Set permissions.** Turn on "answer my questions", "improve the model" or "usage statistics", each for 7, 14, 30 or 90 days, and watch the days-left bars.
2. **Use the AI.** Ask it about your files. With the permission off, the question is blocked and the block shows up in red in the activity feed.
3. **Move time forward.** The day slider runs tonight's jobs and lets permissions run out. When "improve the model" expires, your files are taken out of the model.
4. **Watch the memory gauge.** It shows how much the model remembers you, against people it never saw.
5. **Press "Forget me".** Every copy is deleted (files, search index, model shard) and you get a signed certificate you can download and check. Change one number in it and the check fails.
6. **Try tampering.** Edit one past event in the ledger and the lock turns red.

Uploads live only in your browser session's memory, are never written to disk, and are wiped when you press "End session" or after 30 minutes.

## Why I built it, and who it helps

- **People** get a plain answer to "what did this app do with my data?" and proof when they ask to be forgotten.
- **Startups building on user data** get consent, audit logs and real deletion as a drop-in layer, instead of building them after a complaint.
- **Compliance teams** get evidence for India's DPDP Act 2023 and GDPR, which both give people the right to withdraw consent and have their data erased.

## Results

The benchmark asks the question that matters: after a user is deleted, can an attacker who holds their files still tell that the model was trained on them?

Data: 36,372 real product listings from Wayfair's public WANDS catalog (212 product classes), spread across 2,000 simulated users. 1,200 users' data trains the app's model, 400 users are the attacker's own reference data, 400 are strangers nobody trained on, and 100 of the trained-on users ask to be forgotten. The attack is a calibrated membership-inference attack: it compares the model's confidence on a user's listings with a reference model's, averaged per user. AUC 0.5 means the attacker can't tell them from strangers; 1.0 means they always can.

| Setup | Accuracy | Seconds per deletion | Attack AUC if only the files are deleted | Attack AUC after unlearning | Kept users, after | Same as full retrain |
|---|---|---|---|---|---|---|
| Single model, retrain on every deletion | 93.1% | 26.9 | 0.984 | 0.539 | 0.976 | yes |
| SISA, 5 shards | 90.5% | 5.0 | 0.905 | 0.567 | 0.868 | yes |
| SISA, 10 shards | 87.9% | 2.1 | 0.774 | 0.556 | 0.728 | yes |

What this shows:

1. **Deleting the files alone leaves the model remembering you.** With the files gone but the model unchanged, the attack still picks out the deleted users with AUC 0.98 for a normal model.
2. **Unlearning removes that.** After the shard is retrained the attack drops to 0.54 to 0.57. For 100 users against 400 strangers the 95% margin of error on an AUC is roughly ±0.065, so that is within noise of a coin flip. Since the unlearned model is identical to one retrained from scratch without those users (checked by fingerprinting every shard), no deletion method can do better on this data.
3. **The trade-off is clear and tunable.** 5 shards make each deletion 5.4 times faster than a full retrain for 2.5 points of accuracy; 10 shards make it 13 times faster for 5.2 points. Sharding also makes every user harder to pick out even before deletion (0.98 down to 0.77), a privacy gain on its own.

Full numbers, including the uncalibrated attack, are in `results/benchmark.json`.

## How it works

```
upload ──► PII scan ──► raw store ──┐
                                    │   every read goes through consent check ──► ledger (hash chain + Merkle root)
consent (purpose, days) ────────────┤
                                    ├──► search index (BM25, scoped to the owner)
                                    ├──► shared model (SISA: 5 isolated shards, each TF-IDF + linear SVM)
                                    └──► usage statistics
retention check / "forget me" ──► purge store, index, model shard ──► verify ──► signed certificate
```

Design points worth knowing:

- **Each shard has its own vocabulary.** A shared TF-IDF vocabulary fitted on everyone's data would itself leak deleted users (their rare words and IDF weights stay behind). Isolating the whole pipeline per shard is what makes the deletion exact.
- **Expired permission means the data leaves that use.** When "train the shared model" expires, the user's data is unlearned from the model; when every permission has expired, the files themselves are deleted.
- **The ledger never holds content.** Record ids are salted and hashed, uploads log only the kinds and counts of personal data found.
- **Search is private by construction.** Users can only search their own files; the deletion probe is the only search that looks across everyone, to make sure a deleted file can't be found by anyone.

## Honest limits

- The users in the benchmark are simulated owners of real listings, because WANDS has no owner field. The text, labels and attack are real.
- The certificate is signed with HMAC, so checking it needs the app's key. A production system would use a public-key signature and publish ledger roots to an outside transparency log.
- SISA covers models trained this way. It doesn't make an existing large language model forget; that needs approximate unlearning methods, which give weaker guarantees.
- The memory gauge compares you with groups of people the model never saw. Even before training, some people look more "familiar" than others by chance, so the site shows your starting level next to it.
- The personal-data scanner is rule-based (fast, explainable, checksum-validated). It won't catch names or addresses written in free text.

## Run it

```bash
pip install -r requirements.txt
make test        # 18 tests: ledger tampering, Merkle proofs, PII checksums, consent expiry, deletion, retention, exact unlearning, the website end to end
make web         # the website at http://localhost:7860
make benchmark   # downloads WANDS (90 MB) and reproduces the table above, about 10 minutes on a laptop CPU
```

The `Dockerfile` runs the website as a Hugging Face Docker Space or on any container host (FastAPI, no GPU, a small MIT-licensed WANDS sample in `data/`).

## What each file does

| File | What it does |
|---|---|
| `src/forgetme/ledger.py` | Append-only hash-chained event log in SQLite, Merkle root and proofs, tamper detection |
| `src/forgetme/policy.py` | Consent per purpose with expiry and revocation |
| `src/forgetme/pii.py` | Finds emails, Indian phone numbers, PAN, Aadhaar (Verhoeff), card numbers (Luhn), UPI ids, IP addresses; redaction |
| `src/forgetme/index.py` | BM25 search index that can truly remove documents |
| `src/forgetme/unlearn.py` | SISA training: sharded isolated models, forgetting by retraining one shard, model fingerprints |
| `src/forgetme/audit.py` | Membership-inference scoring, AUC, signing and checking certificates |
| `src/forgetme/app.py` | Ties it together: upload, consent, search, training, statistics, retention, forget-me with checks |
| `src/forgetme/report.py` | The per-user report: used, deleted, still held, permissions left |
| `experiments/run_benchmark.py` | The deletion benchmark behind the table |
| `src/forgetme/demo.py` | Builds each visitor's world: 30 simulated sellers, held-out strangers, your sample files |
| `web/server.py` | FastAPI backend, one private in-memory session per visitor |
| `web/static/` | The Mac-style widget website (HTML, CSS, JavaScript, no outside assets) |

## Data

Product listings from [WANDS](https://github.com/wayfair/WANDS) (Wayfair, MIT license). `data/demo_listings.csv` is an 878-listing sample for the demo; its license is in `data/WANDS_LICENSE.txt`.

## References

Bourtoule et al., "Machine Unlearning" (IEEE S&P 2021), for SISA training. Shokri et al., "Membership Inference Attacks Against Machine Learning Models" (IEEE S&P 2017), and Carlini et al., "Membership Inference Attacks From First Principles" (2022), for the attack and its calibration.
