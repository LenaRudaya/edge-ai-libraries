<!-- SPDX-FileCopyrightText: (C) 2026 Intel Corporation -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Running benchmark suites from `perf_helpers.cli`

**Proposed design**. Nothing in this document is implemented yet.

## 1. Context

### What a suite is

A benchmark suite is a YAML file in `vippet/benchmarks/`. It lists workloads. A workload is
one pipeline, the variants to run (`cpu`, `gpu`, `npu`) and the stream counts for each variant:

```yaml
name: Manufacturing Suite            # slug: manufacturing-suite
workloads:
  - pipeline_id: defect-detection
    variants:
      - name: cpu
        number_of_streams: [1, 4, 8, 12]
```

ViPPET loads the suites at startup (`db_seed.py`) and serves them at `GET /benchmarks` and
`GET /benchmarks/{slug}`. The available suites are `metro-suite`, `retail-suite` and
`manufacturing-suite`.

### How the UI runs a suite today

`POST /benchmarks/{slug}/run` starts a background thread in `BenchmarkManager`. For each
test case (pipeline × variant × stream count), in order and **one at a time**, it:

1. runs one performance job with one spec and N streams, for 30 s, with output and metadata
   disabled and latency metrics on;
1. stores FPS, latency, CPU/GPU/NPU/memory/power usage and scores in the database
   (`BenchmarkSuiteRun` → `BenchmarkWorkloadRun` → `BenchmarkTestCaseRun`).

If a variant or device is missing, the test case is `skipped` and its workload is `failed`.
There are no retries. Results are shown in the UI and exported through
`GET /benchmarks/{slug}/run/{run_id}/csv`.

### How `perf_helpers` runs today

The CLI builds a matrix of pipelines × variants × `--streams`. Each matrix entry becomes a
pytest case that runs one `POST /tests/performance` job. The CLI samples hardware metrics
itself (`hw_monitor.py`) and writes JSON, CSV, HTML and a log to `results/bench_*/`.

A suite has the same shape as this matrix, with a fixed list of entries. So the CLI can run
a suite with the code it already has.

### Streams vs jobs vs specs

| Term       | Meaning                                                                                                                                                                                                                                                                                                |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Job**    | One `POST /tests/performance` call. All of its streams start together and are stopped together (`Dlsps2PipelineRunner`). Only one job can run at a time: `ExecutionCoordinator` answers a second job with 409.                                                                                         |
| **Spec**   | One entry of `pipeline_performance_specs`: a pipeline variant plus `streams: N`. A job can have several specs, for different pipelines.                                                                                                                                                                |
| **Stream** | One copy of the pipeline graph with its own source and sink names (`apply_stream_identifiers`), run as its **own DLSPS instance** (`POST /pipelines` per stream, all in the unpinned worker). Each stream decodes the input video itself. With `max_runtime > 0` and output disabled, the video loops. |

The runner measures FPS **for each stream** (`stream_fps` in `dlsps2_runner.py`), but the
job exposes only `total_fps`, `per_stream_fps` (= total / streams), `min_stream_fps` and
`streams_per_pipeline`. So when several pipelines run together in one job, the API does
not show FPS per pipeline (see [§8](#8-phases)).

## 2. Goals and non-goals

### Goals

- Run one or more suites with `perf_helpers.cli` and `make test-performance`.
- Add the suite results to the existing performance report (JSON, CSV, HTML).
- Stay as close to a UI run as is reasonable, and list every difference.

### Non-goals (phase 1)

- Running cases concurrently.
- Scores (performance, efficiency, total).
- Showing CLI runs in the UI's run history.
- Suite files kept locally. Suites always come from the server.

## 3. Decisions

| #   | Decision                                                                                                                                                                                                                    |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | The CLI expands the suite itself from `GET /benchmarks/{slug}` and runs each case through `/tests/performance`. It does **not** call `POST /benchmarks/{slug}/run`.                                                         |
| D2  | Suite mode and pipeline mode cannot be combined. `--pipelines` or `--streams` on the command line together with `--suites` is an error. A `pipelines` or `stream_counts` value from YAML is ignored, with an INFO log line. |
| D3  | `--suites` takes slugs separated by commas, or `'*'`. YAML key: `benchmark.suites`. Unknown slugs follow `--on-unknown-id`.                                                                                                 |
| D4  | A case that appears in several suites runs once in each suite.                                                                                                                                                              |
| D5  | Phase 1 runs cases one at a time. Concurrent runs are phase 3 (§8).                                                                                                                                                         |
| D6  | The Makefile gets a `PERF_SUITES` variable.                                                                                                                                                                                 |
| D7  | The report gets suite, suite name and workload fields, the HTML is grouped by suite, there is a summary for each suite, and the expanded suite is stored in `config`.                                                       |
| D8  | The suite decides the stream counts. `--variants`, `--skip-variants` and `--skip-pipelines` still filter cases. If they remove any case, the suite is marked **partial**.                                                   |
| D9  | The runtime defaults to 30 s, as in the UI. `--max-runtime` can override it; the report then marks the suite "not comparable to UI".                                                                                        |
| D10 | Suite mode sends `enable_latency_metrics=true` and reports latency avg, min and max.                                                                                                                                        |
| D11 | A missing variant or device makes the case `skipped`, and the workload is marked `failed` (as in the UI). Skipped cases do not change the exit code.                                                                        |
| D12 | `--max-retries` still applies. The report records the number of attempts for each case.                                                                                                                                     |
| D13 | Scores come in phase 2 (§8).                                                                                                                                                                                                |
| D14 | CLI runs do not appear in `GET /benchmarks/{slug}/runs`.                                                                                                                                                                    |
| D15 | Cases run in suite order.                                                                                                                                                                                                   |
| D16 | The model install and video download preflight checks run on the pipelines of the selected suites.                                                                                                                          |
| D17 | `--dry-run` prints the expanded tree, with the status of each case and an estimated duration.                                                                                                                               |
| D18 | The summary for each suite has a header and one FPS table per workload.                                                                                                                                                     |
| D19 | A pipeline or variant that the suite names but the server does not have makes the case `skipped`. `--on-unknown-id` does not apply to these.                                                                                |
| D20 | If no case is left to run, the CLI exits with an error before submitting any job.                                                                                                                                           |
| D21 | Tests: unit tests only. The acceptance check is a manual run.                                                                                                                                                               |

## 4. Interface

### CLI and YAML

| Setting       | Flag             | YAML key           | Default               |
| ------------- | ---------------- | ------------------ | --------------------- |
| Suites to run | `--suites SLUGS` | `benchmark.suites` | empty (pipeline mode) |

If `benchmark.suites` is empty, the CLI runs pipelines, as it does today. If it is set, the
CLI runs suites. In suite mode, other settings behave as follows:

| Setting                                                                                       | In suite mode                                                        |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `--pipelines` / `benchmark.pipelines`                                                         | Error if given on the command line; ignored with INFO if set in YAML |
| `--streams` / `benchmark.stream_counts`                                                       | Error if given on the command line; ignored with INFO if set in YAML |
| `--variants`, `--skip-variants`, `--skip-pipelines`                                           | Filter the cases; the suite becomes **partial**                      |
| `--max-runtime`                                                                               | Default 30 s; any other value marks the suite "not comparable to UI" |
| `--max-retries`, `--on-unknown-id`, models, videos, `--formats`, `--dry-run`, `--report-only` | Same as in pipeline mode                                             |

Exit codes reuse the existing ones:

- `2`: a conflicting flag (D2), or no cases left to run (D20);
- `4`: an unknown suite slug, when `on_unknown_id` is `fail`.

### Makefile

```makefile
test-performance: $(VENV_SENTINEL) ## Run performance benchmarks
	set +u; . ./$(VENV_DIR)/bin/activate; set -u ;\
	PYTHONPATH=vippet/tests/performance PERF_CONFIG=$(or $(PERF_CONFIG),default) \
		python -m perf_helpers.cli $(if $(PERF_SUITES),--suites $(PERF_SUITES)) $(PERF_ARGS)
```

```bash
make test-performance PERF_SUITES=manufacturing-suite
make test-performance PERF_SUITES=metro-suite,retail-suite PERF_ARGS="--skip-variants npu"
make test-performance PERF_SUITES='*' PERF_ARGS="--dry-run"
```

## 5. Expanding a suite into cases

For each selected suite, in the order given in `--suites` (or in API order for `'*'`):

1. `GET /benchmarks/{slug}`. If the slug is unknown, apply `--on-unknown-id`: `fail` stops
   the run with exit code 4; `warn` adds a skipped placeholder case.
1. For each workload, and each of its `test_cases` (`variant_id`, `streams`), in the order
   the API returns them, which is the order the UI runs:
   - Find the variant by id or name, as `_resolve_variant_id` does on the server.
   - If the pipeline or variant does not exist on the server → `skipped`
     ("pipeline/variant not found on server").
   - If the device is missing (from `GET /devices`) → `skipped`, as in the UI.
   - If a CLI filter removes the case → `filtered`, and the suite becomes partial.
   - Otherwise → the case runs.
1. Run the model and video preflight checks on the pipelines of the cases that run. Cases
   whose model or video was declined become `skipped`.
1. If no case is left to run, stop with exit code 2. The message lists each suite and the
   filters that removed its cases.

Each case is one pytest case with id `<suite>/<pipeline>/<variant>/<streams>`. It sends
the existing request body with these additions:

```json
"execution_config": {
  "output_mode": "disabled",
  "max_runtime": 30,
  "enable_latency_metrics": true
}
```

Latency is read from `latency_tracer_metrics` in the job status and combined over streams:
average of `avg_ms`, lowest `min_ms`, highest `max_ms`. If the server has no tracer
configured, the columns are empty and the job's `details` note is copied into the report.

### Dry run

```text
manufacturing-suite (Manufacturing Suite)        runtime 30 s, partial: --skip-variants npu
└─ defect-detection
   ├─ cpu   1, 4, 8, 12                          run
   ├─ gpu   1, 4, 8, 12                          run
   └─ npu   1, 4, 8, 12                          filtered (--skip-variants npu)
8 cases to run, ~4 min (cases × runtime, without setup time)
```

## 6. Report changes

Pipeline mode stays as it is; new fields are empty there. The new CSV columns go **at the
end**, so the positions of existing columns do not change.

### JSON / CSV: new fields for each case

| Field                                                | Example                                         |
| ---------------------------------------------------- | ----------------------------------------------- |
| `suite_slug`, `suite_name`                           | `retail-suite`, `Retail Suite`                  |
| `workload`                                           | `goods-detection`                               |
| `case_status`                                        | `completed` / `failed` / `skipped` / `filtered` |
| `skip_reason`                                        | `variant 'npu' not found on server`             |
| `attempts`                                           | `1`                                             |
| `latency_avg_ms`, `latency_min_ms`, `latency_max_ms` | `41.2`, `30.8`, `77.5`                          |

**JSON `config`**

- `mode`: `pipelines` or `suites`.
- `suites[]`: `slug`, `name`, the expanded definition as returned by the API, `partial`
  with the filters that caused it, `max_runtime`, and `comparable_to_ui`.

**JSON `summary.suites[]` and HTML**

The HTML has one section per suite, containing:

- **Header:** name, slug, partial flag, runtime, and counts of completed, failed and
  skipped cases.
- **One table per workload:** a row for each variant, a column for each stream count, and
  FPS per stream in each cell, plus a status column:

  | Variant | 1    | 4    | 8    | 12   | Status                   |
  | ------- | ---- | ---- | ---- | ---- | ------------------------ |
  | cpu     | 61.0 | 32.4 | 17.9 | 11.8 | completed                |
  | npu     | –    | –    | –    | –    | failed (skipped: no NPU) |

The existing FPS, utilisation and power charts are drawn for each suite. `--report-only`
can rebuild the HTML from the JSON alone.

## 7. Differences from a UI run

| Aspect                    | UI (`POST /benchmarks/{slug}/run`)                    | CLI (phase 1)                                    |
| ------------------------- | ----------------------------------------------------- | ------------------------------------------------ |
| Who drives the run        | Server thread                                         | CLI, one `/tests/performance` job per case       |
| Run history               | Stored in the DB, listed in `/benchmarks/{slug}/runs` | Not stored; results in `results/bench_*/`        |
| Runtime                   | Fixed 30 s                                            | 30 s by default; can be overridden (flagged)     |
| Hardware metrics          | metrics-manager SSE (`benchmark_metrics.py`)          | `hw_monitor.py` sampler                          |
| Latency source            | metrics-manager SSE; avg/min/max with stddev          | Job status `latency_tracer_metrics`; avg/min/max |
| Retries                   | None                                                  | `--max-retries` (default 2)                      |
| Missing model or video    | No preflight step                                     | Install or download prompt; declined → skipped   |
| Filters                   | None                                                  | `--variants`, `--skip-*` → partial suite         |
| Scores                    | Performance, efficiency, total                        | None (added in phase 2)                          |
| Missing variant or device | Case skipped, workload failed                         | Same                                             |
| Output                    | UI + CSV export                                       | JSON, CSV, HTML, log                             |

Because metrics and latency come from different sources, CLI and UI numbers can differ a
little even on the same machine.

## 8. Phases

The work is split into three phases. Each phase can ship on its own.

| Phase                             | Adds                                                                 | Needs backend changes? | Depends on                 |
| --------------------------------- | -------------------------------------------------------------------- | ---------------------- | -------------------------- |
| **1. Suites, one case at a time** | `--suites`, expansion, report changes (§4–§6)                        | No                     | –                          |
| **2. Scores**                     | Performance, efficiency and total scores in the report, as in the UI | No                     | Phase 1                    |
| **3. Concurrent runs**            | Several pipelines of a suite running at the same time                | Yes                    | Phase 1 (phase 2 optional) |

Phases 2 and 3 do not depend on each other and can be done in either order.

### Phase 1: suites, one case at a time

Everything in §4–§6. This is the scope of the first implementation.

### Phase 2: scores

What the scores are: see `managers/benchmark_scoring.py`. In short, for each case:

- performance = `total_fps`
- efficiency = FPS / power in watts (or FPS / mean utilisation % when power is not
  measured)
- total = √(performance × efficiency)

Workload and suite scores are averages over the completed cases (`aggregate_scores`).

Plan:

- Copy the pure formulas from `managers/benchmark_scoring.py` into `perf_helpers`. Importing
  the module would pull backend dependencies into the test venv.
- Compute them from `hw_monitor` data and label them **"CLI score"**. They are not directly
  comparable to UI scores.
- A parity unit test feeds the same fixed inputs to the backend formulas and to the copy.

### Phase 3: concurrent runs

Goal: run several pipelines of a suite at the same time, and still report FPS for each
pipeline.

#### What is possible today

| Approach                                                     | Works today? | Limitation                                                           |
| ------------------------------------------------------------ | ------------ | -------------------------------------------------------------------- |
| One job with several specs (pipelines A + B, N streams each) | Yes          | The API shows FPS only for the job as a whole, not for each pipeline |
| Several jobs in parallel                                     | No           | `ExecutionCoordinator` allows one job at a time (409)                |

#### What concurrency needs

1. **Backend: FPS per spec.** Add an FPS breakdown for each spec, or each pipeline
   (`total_fps`, `per_stream_fps`, `min_stream_fps`), to `PerformanceJobStatus`. The
   runner already measures FPS for each stream (`stream_fps`), and each stream is its own
   DLSPS instance with a unique name, so this is mostly grouping and exposing existing
   values. Do the same
   for `latency_tracer_metrics`.
1. **Suite format: say what runs together.** For example, a `concurrent_groups` list, or a
   rule such as "all workloads at the same stream count run as one job". This needs a
   schema change in `db_seed.py` and in the API models.
1. **Hardware metrics.** CPU, GPU, NPU and power usage can only be measured for the whole
   job, not for each pipeline. The report must say so. If phase 2 is done, efficiency
   is only defined for a group, not for each workload.
1. **CLI.** Build one multi-spec payload per group, and add report rows for each spec in
   the group plus one group row.
1. **Not planned: lifting the one-job lock.** Parallel jobs would compete for the GPU and
   NPU, and their metrics could not be told apart. A multi-spec job is the better path.

## 9. Test plan

Unit tests in `vippet/tests/unit/`:

- `performance_suites_test.py` (new):
  - suite expansion and case order;
  - conflict errors (D2);
  - filters and the partial flag;
  - unknown slugs, with `fail` and `warn`;
  - pipelines or variants missing on the server, and missing devices;
  - several suites containing the same case (D4);
  - the error when no case is left (D20);
  - latency combined over streams.
- `performance_settings_test.py`: `--suites` and YAML parsing; INFO log for ignored YAML keys.
- `performance_reporters_test.py`: new JSON/CSV fields, CSV columns at the end, suite
  summary, HTML sections for each suite, `--report-only` on a suite run.
- `performance_console_test.py`: the dry-run tree.

**Acceptance:** `make test-performance PERF_SUITES=manufacturing-suite` completes, and its
report shows the suite summary next to a UI run of the same suite on the same machine.

## 10. Risks and open items

- **Server changes in suite content.** The suite is fetched at run time, and the
  expanded definition is stored in `config`, so the run can be reproduced later.
- **Long runs.** `PERF_SUITES='*'` with 4 stream counts and 3 variants for each workload runs
  dozens of cases. `--dry-run` shows the estimated duration.
- **Variant names.** Suites use `cpu`/`gpu`/`npu`. If a pipeline's variants are renamed,
  cases are skipped (D19) instead of failing the run.
- **Latency depends on the server.** Without `DLSPS2_GST_TRACERS` and `DLSPS2_OTEL`, the
  latency columns stay empty. This is reported, not treated as an error.
