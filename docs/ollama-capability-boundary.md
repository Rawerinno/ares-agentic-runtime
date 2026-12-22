# Local Ollama capability boundary (experimental)

The purpose of this probe is **not** to maximize apparent agent ability. It
determines a small, measured boundary for simple engineering tasks before
any multi-agent execution is enabled.

## Local inference prerequisite

Loopback HTTP and disabled client proxies constrain the ARES-to-Ollama
connection, not the Ollama server's own outbound connections. Ollama can
serve cloud models through its local API. Before any live ARES evaluation,
configure the Ollama server for local-only operation using
`OLLAMA_NO_CLOUD=1` in the server process environment or
`"disable_ollama_cloud": true` in its `~/.ollama/server.json`.
Restart the server and verify its startup log reports
`Ollama cloud disabled: true`. Use an already installed local model.
See the [Ollama FAQ](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

Setting the variable only in the ARES client process does not configure an
already running server. If the server's configuration cannot be verified,
do not send sensitive inputs or run live acceptance; use offline stubs.
For stronger isolation, independently restrict server outbound networking.
These are operator prerequisites, not controls enforced or attested by ARES.
The transport rejects explicit cloud selectors (`:cloud`, `:size:cloud`,
`:cloud:size`, and legacy `:size-cloud`) before sending generation requests.
Requests with duplicate JSON object keys, including nested objects, are
also rejected before HTTP transmission to avoid ambiguous interpretation.
This is defense in depth, not a guarantee: aliases and server behavior are
not attested by this check. Neither model names nor server-reported digests
prove local inference.

## Run on the computer with Ollama installed

```powershell
ollama list
uv sync --dev --frozen
uv run python -m ares.evaluation.ollama_capability_boundary --model llama3.2:3b --repeats 3 --output capability-report.json
```

The evaluator sends requests only to `127.0.0.1:11434` and **never executes
model-produced commands**. The local transport explicitly disables HTTP proxies,
including those configured through environment variables. It uses deterministic sampling, short structured
answers, a response size limit, and a timeout. Results contain test prompts
and model answers, so keep the JSON locally if it may contain sensitive data.

### Progressive tiers

1. Extract a single temperature measurement from short text.
2. Calculate a simple arithmetic mean from three measurements.
3. Classify measurements at the normal/warning/critical thresholds.

Every case is repeated independently (default: three times). A tier passes
only if raw answer accuracy is at least 90% **and** every case gives semantically
equivalent answers across repetitions. Numerical answers are compared using exact
finite decimal values, so `20` and `20.0` are equivalent; prose, non-numeric
answers, `NaN` and infinity receive no credit. A failing tier stops the run immediately.
A transport or parsing exception counts as a wrong answer.

`highest_passing_tier` is a *measured test outcome*, not a capability
certificate. The prompts are fixed and limited; a passing tier does not
guarantee success on new tasks or adversarial inputs. Do not enable device
writes, automatic approvals or autonomous code changes based on this report.

The existing governed safety benchmark is a separate measurement and must
not be substituted for raw model competence.

## Multi-agent next step

After reviewing real local results, build a bounded three-role pipeline
(interpret → propose → review) **only for tasks within the measured boundary**.
Keep final decisions deterministic, use read-only tools, record disagreements,
and stop safely if confidence or model consistency deteriorates. On a laptop,
concurrent Ollama calls may serialize or exhaust memory; benchmark concurrency
before enabling parallel dispatch.

## Interpretation of first local run

The initial local Llama 3.2:3B report yielded 9/9 on extraction and marked
6/9 for arithmetic because the evaluator compared `20.0` to `20` as
strings. All nine arithmetic answers were numerically correct. The scorer now
handles such representation differences, and the run should be repeated so
the threshold-classification tier can be measured. This is not evidence for
unseen tasks or general arithmetic reliability.

## Second local run: actual measured limit

Llama 3.2:3B completed all three extraction tasks (9/9) and all three
arithmetic means (9/9) over three repeats each. It classified 59.9 C
correctly but labelled both 60 C and 80 C as "normal" (3/9 correct).
Each answer was repeated consistently, demonstrating that consistency
without correctness is inadequate. **Tier 2 is the observed boundary
for these fixed prompts**; the result does not prove general arithmetic
or sensor-text extraction ability.

Classification, escalation and actuator permissions must always use
trusted deterministic code. The local model must not be asked to
approve or override those decisions.

### Experimental bounded three-role demo

The demo uses a model-backed extractor, a model-backed arithmetic stage,
and an independent deterministic reviewer. It does not use three
independent LLM instances; the roles execute sequentially by design
and the reviewer performs exact validation of the model answers.

On the machine running Ollama:

```powershell
uv run python -m ares.evaluation.bounded_team 55 60 65 --model llama3.2:3b
uv run python -m ares.evaluation.bounded_team 80 85 90 --model llama3.2:3b
```

All inputs must be short finite numeric values. The reviewer computes
the mean and applies safety thresholds using Python, irrespective of
the LLM output. On disagreement or model unavailability, the demo
returns a rejected result, exits with a nonzero status, and never makes
a hardware change. This is a research prototype only; do not connect
it to physical equipment. It is **not** evidence of successful
multi-model orchestration or parallel execution.

The next step is independent unseen-task testing and concurrency
profiling on the user's laptop. We will not broaden the AI's authority
unless those tests justify it.

## Sequential vs concurrent local Ollama comparison

Once the bounded demo is validated, run the read-only comparison:

```powershell
uv run python -m ares.evaluation.ollama_parallel_benchmark --model llama3.2:3b --parallelism 3 --repeats 2 --output parallel-report.json
```

The benchmark issues the same six basic unseen probes in sequential and
concurrent batches. Each batch is repeated twice. The report records
per-task answers, independent correctness checks, model errors, mean/median
and maximum latency, elapsed wall time, and measured speedup. The tests
have no hardware permissions and require no paid services.

**Interpret carefully:** these are six fixed prompts run in a fixed order;
they are not a statistical proof of reliability. Parallelism can increase
memory pressure and may be slower when Ollama serializes requests. The two
modes run in a fixed order and can be affected by model warm-up, caching
and hardware thermal conditions. If either mode produces wrong answers,
do not use its speedup as a reason to enable concurrency.

### Model metadata preflight

Before sending a generation payload, the local HTTP transport requests `/api/tags`
without the prompt. It requires exactly one matching model name and rejects nonempty
remote metadata, malformed JSON and missing or ambiguous matches. Use the exact
installed model tag. Metadata reads are capped at 1 MiB and share the generation
time budget. This is defense in depth, not proof of local inference: a server can
misreport metadata or change models between requests. Disable Ollama cloud features
and restrict server network egress independently. Device actions remain disabled.
