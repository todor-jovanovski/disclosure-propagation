# Running the language-model steps

How to run every language-model step once a GPU is available: what to serve, how to check the server before trusting it with a run, the order of the runs, and how long each takes.
Every other step runs on a laptop and is already built (README status); the models' outputs are cached as the record ([ADR-0017](adr/0017-pipeline-and-reproducibility.md)), so a step interrupted at any point resumes where it stopped.

## The hardware and what fits on it

The in-house machine has two RTX 3090s with 24 GB each, joined over PCIe without NVLink, and is shared with other users, so each run needs a GPU arranged in advance (thesis notes, chapter 9).
One vLLM server per GPU, each serving one model, is the simplest arrangement: a model that fits one card gains nothing from tensor parallelism over PCIe.

| Model | Role | Weights on one 3090 | Fits with a 16,384-token context |
|---|---|---|---|
| `openai/gpt-oss-20b`, revision `6cee5e81ee83917806bbde320786a8fb61efebee` | Research model, expected main (ADR-0011) | 13-15 GB (MXFP4) | Yes: about 280,000 tokens of KV cache, so 64 sequences of 4,000 tokens |
| Gemma 3 27B, instruction-tuned, 4-bit (a QAT-derived AWQ or W4A16 checkpoint) | Research model candidate from another family | about 19 GB | Barely: a few sequences at once; about 5 to 10 times slower than gpt-oss-20b, whose experts activate 3.6 billion parameters a token |
| `Qwen/Qwen3-32B-AWQ` | Gold set pre-fill, never a Research model | about 19 GB | Not on one card at this context (its KV cache takes about 4 GB per 16,000-token sequence); serve it on both cards (`--tensor-parallel-size 2`) or use `Qwen/Qwen3-30B-A3B` in 4 bits on one |

Gemma 3's knowledge cutoff is August 2024 by its model card, and gpt-oss's June 2024, so both qualify as Research models; Qwen3's is undocumented, which is why it can only pre-fill (spec 8).
Pin every checkpoint by its Hugging Face commit, put that commit in `DISPROP_LLM_REVISION` (or `DISPROP_PREFILL_REVISION`), and record the vLLM version and image digest in `DISPROP_LLM_RUNTIME`, since kernels change outputs across versions.

## How long it takes

Measured on our corpora with a stand-in server that logs every prompt (o200k tokens, gpt-oss's encoding family), with output lengths assumed until the development run measures them, and at published rates for gpt-oss-20b under vLLM on one RTX 3090: about 10,500 prompt tokens a second (LocalMaxxing, vLLM 0.32, 8K context) and 1,572 to 2,276 generated tokens a second at 32 to 64 requests at once (OINF, vLLM 0.31, December 2026).

| Run | Calls | Prompt tokens | Output tokens | One RTX 3090 |
|---|---|---|---|---|
| Development corpus (190 reports, 1,600 disclosures) | about 7,000 | 18 million | 4 million | 1 to 2 hours |
| Gold corpus pre-fill (Qwen3), the labeled items only | about 3,000 | 7 million | 2 million | 1 to 3 hours on two cards |
| Gold corpus, one candidate (278 reports, 534 disclosures) | about 10,000 | 22 million | 5 million | 2 to 3 hours (gpt-oss-20b); a day or more (Gemma 3 27B) |
| Full corpus (64,101 reports, 598,373 disclosures) | about 5.8 million | 11.8 billion | 2.8 billion | 19 days as [served below](#serving); 7 on both cards with [every setting](#making-it-faster) |

The full corpus splits as follows (billions of tokens, prompt and output): Link extraction 3.80 and 0.78 over 1.73 million windows (27 per report on the Gold set's 50 sampled reports), entity resolution about 1.35 and 0.24, Novelty about 2.00 and 0.37, Shock statements 2.39 and 0.96, Reported figures 1.05 and 0.19, classification 0.46 and 0.06, statement counterparties about 0.56 and 0.12, brand names 0.22 and 0.03.
4.7 billion of the prompt tokens are the tasks' instructions, repeated in every call, which vLLM's prefix cache computes once per batch when it is on.
Resolution, Novelty and counterparties depend on outputs no stand-in can give (how many counterparties the records name, how many Channels have earlier statements), and the share of screened 6-Ks and officer changes that are Events is taken as one half and a third; the development run measures all of them: `disprop model usage` prints each task's calls, prompt and output tokens per call and the pace of the last hour, from which the full corpus's time follows.

## Making it faster

Only the full corpus runs long enough to matter.
Its time follows from the token counts above, 10,500 prompt tokens a second and a decoding step of 12.6 ms plus 0.147 ms a call, which fits OINF's load test at 32 and 64 calls:

| Server | One RTX 3090 | Both cards |
|---|---|---|
| 64 calls at once, as [served below](#serving) | 19 days | 9 |
| and with 128 calls at once | 16 | 8 |
| and with n-gram speculation | 14 | 7 |
| 64 calls at once, batch invariant | 27 | 13 |

None of these changes what the model reads or is asked.
They are settled on our card before the development run, with [`disprop model check`](#checking-the-server), since the cache holds answers for one runtime.

- **Batch invariance** (`VLLM_BATCH_INVARIANT=1`) stays off: with it a rerun from an empty cache repeats every output, but the cache is the record either way ([ADR-0017](adr/0017-pipeline-and-reproducibility.md)).
  It took 30% of the throughput on an RTX 4090 D and 35% on an H20, with Qwen3-1.7B under vLLM 0.27 ([issue 27433](https://github.com/vllm-project/vllm/issues/27433)), and the tuning that has eased it since covers newer cards than the RTX 3090; the table takes 30%.
  The same issue still lists prefix caching and speculation with it as to be supported, and without prefix caching it would take 34 days.
  One more restart, with the variable set and `--no-async-scheduling`, measures its cost on our card, so that the choice rests on a number of our own.
- **128 calls at once** (`--max-num-seqs 128`) share a step's fixed cost among twice as many.
  Our calls average 2,500 tokens, a third of them instructions held once, so the 281,000 tokens of KV cache hold them.
- **N-gram speculation** (`--speculative-config '{"method":"ngram","num_speculative_tokens":4,"prompt_lookup_max":4,"prompt_lookup_min":2}'`) drafts the next tokens from text that already occurred, which suits outputs that quote their input and repeat their keys.
  vLLM's proposer, replayed on three windows of the gold corpus with outputs written by hand, gives 2.4 to 2.8 tokens a step instead of one.
  A group that extracts quotes as JSON with gpt-oss-120b measured 1.4 times the throughput and identical outputs ([its notes](https://github.com/GiesDSRS/batch-invariant-vllm-a100/blob/main/serve/FLAGS.md)); the table assumes that decoding gets 1.25 times faster, since reasoning is hardly drafted and wrong drafts cost time.
- **More cards** split the work evenly, so eight take an eighth of the time at the same price: RunPod lists an RTX 3090 at $0.50 an hour (15 December 2026), about $170 for the whole corpus in under two days.
  A rented card would serve the same weights and image, which is what ADR-0017 asks of a host, but [ADR-0021](adr/0021-deployment.md) rents nothing.

Reading less saves more, but changes the thesis' data, so each cut is the author's to decide:

| Cut | Saves | Loses |
|---|---|---|
| Shock cards only for Events whose Source has a Link, and for a random sample of the rest | About a sixth of the time | The other Events' Shock cards, which RQ2, the forecasts of Source reactions and the app use |
| Link extraction only from passages that state a concentration or name a Listed firm | A sixth: 58 to 60% of its windows | Counterparties that are not Listed firms, and 3 of the 450 customers that filers tag in XBRL and name in the selected passages of 323 reports |
| Shock statements only from a disclosure's first four windows | 54 to 64% of the 6-Ks' windows, 2 to 3% of the earnings 8-Ks' | Not known before the development run, which can compare the Shock cards with and without the later windows |

Leaving out what the company's previous report said word for word is not worth its complexity: consecutive reports share 14% of the characters read.

## Order of the runs

The critical path runs through the author's labels, not through the GPU: the main Research model is chosen on the Gold set's development split (spec 21), and the full corpus runs only with the chosen model.

1. Serve gpt-oss-20b on one card, check it (below) and run the development corpus: verification rates, output lengths and the prompts' behaviour show what to fix before anything larger.
2. Serve Qwen3 and run the Gold set pre-fill, so the author can label with proposals; blind items, a fifth of the sample, need none and can be labeled before.
3. Run both candidates on the gold corpus, then `disprop gold evaluate --split development` once the development split is labeled; the decision rule picks the model.
4. Fetch the full corpus's documents (about 1.8 million requests at SEC's ten a second, two to three days, on the machine that will hold the store: about 45 GB of compressed raw documents and 30 GB of tables).
5. Run the full corpus with the chosen model, in the order below.
6. Freeze the Pre-registration, then test the hypotheses and run the forecasts, which need no GPU ([below](#after-the-freeze-the-hypotheses-and-the-forecasts)).

## Serving

```sh
# gpt-oss-20b on GPU 0. gpt-oss is told the current date in every prompt, so a fixed one keeps
# outputs from changing by the day; it lies after the corpus's last filing.
CUDA_VISIBLE_DEVICES=0 VLLM_SYSTEM_START_DATE=2027-01-01 \
vllm serve openai/gpt-oss-20b \
  --revision 6cee5e81ee83917806bbde320786a8fb61efebee \
  --host 127.0.0.1 --port 8100 \
  --max-model-len 16384 --max-num-seqs 64 \
  --reasoning-parser openai_gptoss \
  --enable-prompt-tokens-details
```

- Prefix caching, on by default, computes the tasks' instructions once; without it the full corpus would take 24 days instead of 19.
- From vLLM 0.34 the KV cache is sized from the memory free after warm-up, which suits a card other users share; set `--gpu-memory-utilization` only if their servers start after this one.
- Reach the server from the Mac through an SSH tunnel (`ssh -N -L 8100:127.0.0.1:8100 <machine>`), so it never listens beyond the machine.

`.env` on the machine that runs the pipeline:

```sh
DISPROP_LLM_BASE_URL=http://127.0.0.1:8100/v1
DISPROP_LLM_MODEL=openai/gpt-oss-20b
DISPROP_LLM_REVISION=6cee5e81ee83917806bbde320786a8fb61efebee
DISPROP_LLM_RUNTIME=vllm-<version>-<image digest>-2027-01-01
DISPROP_LLM_EXTRA={"reasoning_effort": "low"}
DISPROP_LLM_CONCURRENCY=64
```

The concurrency is the number of calls in flight across all partitions a model step computes at once, so it should equal the server's `--max-num-seqs`, times the cards behind it.
The runtime names whatever changes outputs besides the weights: the version, the image, speculation and the fixed date.

The models' answers are kept in `data/llm/cache.sqlite`, the record: a call is asked once, and one cut off at its token budget stays cut off until its task's budget and version change.
When the store moves to another machine, the cache moves with it (`disprop backup` copies both), or that machine asks everything again and gets some other answers.

## Checking the server

```sh
uv run disprop model check            # the Research model; --role prefill for Qwen3
```

It sends 32 calls of the two largest tasks, Link extraction and Shock statements, one at a time, then all at once twice in different orders, and prints how many outputs agree word for word; then 1,000 calls the server has not seen, as many at once as configured, and prints its pace and how many of them were cut off at their token budget.
Some outputs will differ: a server rounds differently with the calls it computes at once, which can tip the choice of a word and with it what follows.
How much that matters to the statements, `disprop model stability` measures [below](#the-development-and-gold-corpora).
Many cut off would mean budgets too small for this model, which are raised, each with its task's version, before anything larger runs.

The same command chooses among the settings of [Making it faster](#making-it-faster): restart the server with one more of them at a time, keep it if the pace rises, and only then run the development corpus.
The full corpus takes about 35,000 days divided by the output tokens a second that it prints.

Then a smoke test of each task on filings whose answers are known:

```sh
uv run disprop run brand_names -p 0001045810-22-000036            # NVIDIA's fiscal 2022 10-K
uv run disprop run link_records -p 0000004127-21-000058           # Skyworks' 10-K: Apple and others as customers
uv run disprop run disclosure_classes -p 0001564590-22-033741     # TSMC's monthly revenue report: an Event
uv run disprop run reported_figures -p 0001045810-22-000163       # NVIDIA's results
uv run disprop run reported_figures -p 0001375365-23-000004       # Super Micro's preliminary results
uv run disprop run shock_statements -p 0001628280-22-027992       # Spirit AeroSystems' results
```

## The development and gold corpora

One command runs every step in dependency order (`disprop.stages`) and prints a line for each; stopped at any point, it goes on where it was:

```sh
uv run disprop model run
uv run disprop api publish
```

A filing the model cannot finish does not hold back the others: failed partitions are tried again once, a step goes on past them if they are fewer than two in a thousand, and the end of the run names them.
Never add `--upstream`: it would fetch a new SEC snapshot and rebuild the tables built on it.
The last steps build the forecasts' and the hypotheses' rows without any outcome, so on the development corpus they show early whether the models' outputs become features as intended.
For the Gold set, `DISPROP_CORPUS=gold` runs the same steps for a candidate, and `prefill_passages`, `prefill_classes` and `prefill_cards` with `DISPROP_PREFILL_*` for the pre-fill.
`uv run disprop steps --stale` shows what is missing or stale before and after.

Three checks follow, none of which reads an outcome:

- `uv run disprop hypotheses network` compares the Links with the customers filers tag in XBRL and with the baseline networks (RQ1); the 10,892 tagged mentions that name a company are resolved already.
- `uv run disprop model stability` reads 50 disclosures twice more, in the same words and under a reworded prompt, and prints how often each field stays the same.
  The first shows how closely a rerun agrees with the record, which the thesis reports; what the second changes beyond it comes from the wording.
- `disprop model run` also asks, for one Event disclosure in ten, which company it thinks filed the masked text (`reidentifications`).

## The full corpus

`DISPROP_CORPUS=full` covers every Listed firm's annual reports since 2015 and its 8-K Events and 6-Ks; a filing several registrants file together counts once, for the one in the Universe when it was accepted.
Fetch the documents first (`annual_report_documents`, `disclosure_documents`, then the screens, blocks and passages), as `disprop model run --documents` does before the model steps; it needs no GPU, and the 4,847 10-Ks of 2022 are fetched already.
Two baselines need no language model and run beside the model steps:

- `business_words` then `product_similarity`, the product-similarity network by month, take minutes once the 10-Ks' blocks exist (a year of months in about 20 seconds on the Mac).
- `finbert_tone`, the FinBERT tone of every Event disclosure, with the `finbert` extra on the CUDA machine (`uv sync --extra finbert`): about 60 million sentences, at the development corpus's rate per disclosure; the Mac's GPU classifies about 230 a second, about three days, so it belongs on a CUDA card beside vLLM, where BERT's 110 million parameters take little of the memory.

Before the full corpus starts, the author decides its scope, since it takes one card two weeks at best:

- Shock cards for every Event, or for Events whose Source has a Link and a random sample of the rest, which keeps RQ2's Source reactions and RQ3's Transfer while cutting about a sixth of the GPU time.
- Whether the main model must also fit the compute: Gemma 3 27B would take months for the full corpus on these cards, while the decision rule weighs only accuracy.
- Both cards for the full corpus, as one server with `--data-parallel-size 2`: two replicas behind one endpoint, halving the time.

## After the freeze: the hypotheses and the forecasts

Everything here runs on any CPU from the full corpus's tables.
It needs, in this order:

1. The full corpus's steps above.
2. The labels, and with them the choice of the Research model.
3. The items under "To settle before the freeze" in [preregistration.md](preregistration.md), then the author's tag on its commit: `git tag preregistration`.
   Every step below refuses to run without it in the checkout it runs from, so a machine other than the author's fetches it first (`git fetch --tags`).
4. PyTorch, for the autoencoder: `uv sync --extra autoencoder`.

### The Explanatory track

```sh
export DISPROP_CORPUS=full
uv run disprop hypotheses run        # H1, H2, H3 with their robustness runs and Pseudo-Events
uv run disprop hypotheses placebos   # the hundred Rewired placebos, one partition a seed
uv run disprop hypotheses report > hypotheses.md
```

A regression of five million rows on 110 terms takes about 25 seconds and 5 GB; each Rewired placebo rebuilds the Event pairs and their outcomes, about eight minutes from the measured parts (pairs 6, outcomes 1, two regressions 1), so all of them take about thirteen hours and resume where they stopped.

### The Predictive track

```sh
uv run disprop forecast compare --task release-transfer   # the autoencoder's primary comparison, H4d
uv run disprop forecast compare                           # every other outcome and moment
uv run disprop forecast ablate                            # H4a to H4c: ablations, twin, baselines, portfolios
uv run disprop forecast report > comparison.md            # either report again, at any time
uv run disprop forecast report --ablations > ablations.md
```

Each command brings the outcomes and the forecasts' rows up to date, tunes and forecasts each test year from 2020 to October 2024 with every forecaster of its suite, scores and tests them, and prints its report.
It skips whatever is current, so a run stopped at any point goes on where it was, and the second command reuses the main model of the first.
It keeps the forecasts' rows as it first built them, since the live system changes the store every night and the evaluation would otherwise start over; `--rebuild` brings them up to date, and with them every forecast.
Measured on the author's MacBook (M3, 16 GB) with 1.1 million stand-in rows of 493 columns, the last test year takes 12 minutes to tune on the features, 11 with the autoencoder and 4 with principal components, and the first 1, 8 and 1; from these the primary comparison takes about two and a half hours and all six outcomes about ten, the autoencoder's training half of it.
The ablations are LightGBM on fewer columns, so each costs at most what the features do, and the linear twin about a minute a year.
A partition needs about 6 GB of memory and the Event pairs before them 9 GB, and twice the linked pairs would need twice that; the forecasts take some 3 GB of disk a suite.
They use every core; on a machine shared with others, `OMP_NUM_THREADS=8` before the command leaves the rest free.

### The Final holdout and the live system

The Final holdout stays out of all of it until the author opens it, once, with `git tag final-holdout` on the commit whose models are final.
Then:

```sh
uv run disprop forecast compare --holdout
uv run disprop forecast ablate --holdout
uv run disprop hypotheses run --holdout     # HL
uv run disprop forecast train               # the product's models, on everything resolved by today
uv run disprop forecast serve-history       # the evaluated forecasts in the app's shape
uv run disprop api publish
```

The live system then runs from [deploy](../deploy/README.md): `disprop live forecast` forecasts each new Event, logs it before its outcome exists and publishes, and the app switches to Impact ranges by itself.
