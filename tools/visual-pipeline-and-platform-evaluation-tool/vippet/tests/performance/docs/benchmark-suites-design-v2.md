<!-- SPDX-FileCopyrightText: (C) 2026 Intel Corporation -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Benchmark suites: concurrent runs and CLI runs

**Design v2, draft (2026-12-11).** A suite is run either one test case after another, as
today, or with all its pipelines at once.

Depends on the database migrations change, see §6.6.

| Mark | Meaning                                                      |
| ---- | ------------------------------------------------------------ |
| ✅   | Agreed                                                       |
| 🔧   | Technical proposal to confirm with the ViPPET backend owners |

## 1. Intro

### What we add

1. **Concurrent runs.** Any suite can be run in a second way: **all its pipelines at the same
   time**, as one measurement. It shows whether the device can carry that mix of work and stay
   functional, for example while it is limited to 15 W. A switch chooses the way, in the UI
   and in the CLI.
1. **Suites from the command line.** `make test-performance PERF_SUITES=metro-suite` runs a
   suite and writes the same kind of report files that the CLI performance tests write today.

### What stays the same

- Suite files do not change. The existing suites (Metro, Retail, Manufacturing) run exactly as
  today when the switch is off.
- Runs started from the UI are saved in the run history, as today. They produce no CLI report
  files.
- Runs started from the CLI are **not saved** in ViPPET's database. They produce only the CLI
  report files.

**One engine.** The ViPPET server runs every suite, whether the UI or the CLI asked for it.
So the UI and the CLI get the same numbers and the same scores.

**One run at a time.** While a suite runs, from the UI or from the CLI, nothing else can
start; the other side gets "busy" (HTTP 409). Whoever started a run is the one who stops it.

## 2. Words used in this document

| Word                                   | Meaning                                                                                                                                                                                                                 | Example                                                              |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Pipeline                               | A named video workflow that ViPPET can run                                                                                                                                                                              | Smart NVR                                                            |
| Variant                                | A pipeline built for one device                                                                                                                                                                                         | Smart NVR on GPU                                                     |
| Stream                                 | One running copy of a variant that reads its own input video                                                                                                                                                            | 4 streams = 4 copies, each reading its own video                     |
| Performance job                        | One measurement: start some streams, measure them for the max runtime, stop them                                                                                                                                        | Smart NVR GPU, 4 streams, 30 s                                       |
| Max runtime                            | How long a job measures. It starts when every stream shows its first frame. It is not a timeout.                                                                                                                        | 30 s                                                                 |
| Suite                                  | A predefined list of pipelines, with the variants and stream counts to try, delivered with ViPPET                                                                                                                       | Metro Suite                                                          |
| Workload                               | One pipeline inside a suite file, with the variants and stream counts to try for it                                                                                                                                     | smart-nvr: CPU, GPU, NPU × 1, 4, 8, 12 streams                       |
| Test case                              | One variant at one stream count of a workload. In a sequential run, one performance job.                                                                                                                                | Smart NVR GPU, 8 streams                                             |
| Sequential run                         | Running a suite as today: its test cases one after another                                                                                                                                                              | Metro: 72 jobs, one after another                                    |
| Concurrent run                         | Running a suite with all its pipelines in **one** job                                                                                                                                                                   | Metro: 7 pipelines × 4 streams on GPU, at once                       |
| Suite run, workload run, test case run | The saved records of one run: of the whole suite (with the suite score), of each workload in it (with the workload score), and of each test case (FPS, usage, power, latency). Only runs started from the UI are saved. | Metro run of 11 Dec: 1 suite run, 7 workload runs, 72 test case runs |

"Parallel" in tickets means the same as "concurrent" here.

## 3. How it works today

```text
UI "Run" ─► POST /benchmarks/metro-suite/run ─► BenchmarkManager (a server thread)
                                                  for each test case, one after another:
                                                  ├─ run a performance job (1 pipeline, N streams, 30 s)
                                                  └─ save FPS, usage, power, latency and scores in the DB
UI page  ◄─ GET /benchmarks/metro-suite/run/{id}
```

- A suite is a YAML file in [`vippet/benchmarks/`](../../../benchmarks/). ViPPET loads the
  files into its database at startup ([`db_seed.py`](../../../db_seed.py#L502)). Example,
  [`metro-suite.yaml`](../../../benchmarks/metro-suite.yaml):
  - 7 workloads (pipelines). 4 of them have 3 variants (CPU, GPU, NPU) and 3 have 2 (CPU,
    GPU): 4 × 3 + 3 × 2 = 18 variants.
  - Every variant is tried with 1, 4, 8 and 12 streams, and each (variant, stream count) pair
    is one test case: 18 × 4 = **72 test cases**.
- Each test case is one performance job with **one** pipeline, for a fixed 30 s
  ([`BENCHMARK_TEST_CASE_MAX_RUNTIME_SECONDS`](../../../managers/benchmark_manager.py#L47)).
- Results are stored in three tables, one per level (see §2): suite run → workload run →
  test case run ([`orm_models.py`](../../../orm_models.py#L78)). A Metro run is 1 suite run,
  7 workload runs and 72 test case runs. Scores come from
  [`benchmark_scoring.py`](../../../managers/benchmark_scoring.py).
- **One job at a time, but not for suites.** Performance, density, validation and optimization
  jobs take an execution lock, and a second one is refused with HTTP 409
  ([`tests_manager.py`](../../../managers/tests_manager.py#L368),
  [`tests.py`](../../../api/routes/tests.py#L169),
  [`validation_manager.py`](../../../managers/validation_manager.py#L124),
  [`optimization_manager.py`](../../../managers/optimization_manager.py#L295)). Suites do not
  take it: starting a suite
  checks only that the suite exists ([`start_suite`](../../../managers/benchmark_manager.py#L139)), and its test
  cases run without the lock
  ([`test_performance_sync`](../../../managers/tests_manager.py#L408)). Only the UI prevents a
  second suite, by disabling "Run"
  ([`RunBenchmarkButton.tsx`](../../../../ui/src/features/benchmarks/RunBenchmarkButton.tsx#L45)).
  §5.5 fixes this.
- **Several pipelines at the same time already work, outside suites.** On the UI Performance
  page, "+ Add Pipeline" sends one performance job with several pipelines. But the job only
  reports FPS for the whole job ([`TestsJobStatus`](../../../api/api_schemas.py#L2229)), even
  though the runner measures every stream ([`dlsps2_runner.py`](../../../dlsps2_runner.py#L1687)).
- The CLI ([`perf_helpers`](../perf_helpers/cli.py)) runs its own list of pipelines ×
  variants × stream counts, and writes JSON, CSV and HTML. It cannot run suites.

## 4. Concurrent runs

### 4.1 The switch

A suite can be run in two ways. The suite file is the same; a switch chooses the way.

|                         | Sequential run (today)                              | Concurrent run (new)                                 |
| ----------------------- | --------------------------------------------------- | ---------------------------------------------------- |
| How to choose it        | Switch off (default)                                | UI: "Run all pipelines at once". CLI: `--concurrent` |
| Jobs                    | One per test case, one after another                | **One** job with all the pipelines                   |
| Each pipeline runs with | Every variant and stream count in the file, in turn | One variant and one stream count (§4.2)              |
| Default max runtime     | 30 s per job                                        | 120 s                                                |
| Scores                  | Yes                                                 | No (§4.6)                                            |

The switch is a choice for one run, not a setting of the suite: any suite can be run either
way, and the suite file has no key for it.

### 4.2 One variant and one stream count per pipeline

**Why a choice is needed.** Today's suite files list several variants and stream counts for
each pipeline. Metro lists Smart NVR on CPU, GPU and NPU, each with 1, 4, 8 and 12 streams.
In a sequential run that is fine: each combination is its own test case. In a concurrent run
all pipelines share one job, and each pipeline runs **once**, with **one** variant and
**one** stream count:

- Running every combination at once (Smart NVR on CPU, GPU and NPU, with 1 + 4 + 8 + 12
  streams each) would not resemble any real use of a device, so its result would mean
  nothing. A real device runs each workload once, on one device, not the same workload on
  CPU, GPU and NPU at the same time. Different pipelines may still use different devices:
  for example Smart NVR on the NPU and a VLM on the GPU, as in the example below.
- One variant per pipeline keeps one workload run per pipeline in the stored results (§6.6),
  so the run history and the run details show one row per pipeline.

The performance job API itself would accept two variants of one pipeline in one job: it
refuses only the same variant twice
([`tests.py`](../../../api/routes/tests.py#L833)). The rule comes from this design, not from
the API.

**How the choice is made.**

- A suite written for concurrent runs lists one variant and one stream count per pipeline.
  It needs no choice. Example, a Handheld-like suite in today's file format:

  ```yaml
  name: Handheld 4 Cameras
  description: Four cameras on NPU and a VLM on GPU, on the same device.
  workloads:
    - pipeline_id: smart-nvr
      variants:
        - name: npu
          number_of_streams: [4]
    - pipeline_id: alerting-vlm
      variants:
        - name: gpu
          number_of_streams: [1]
  ```

  One job: 4 Smart NVR streams on the NPU and 1 VLM stream on the GPU, at the same time.

- For suites like Metro, the person who runs it chooses **one variant and one stream count**:
  in the UI with two drop-downs, in the CLI with the filter options it already has. Example:
  `make test-performance PERF_SUITES=metro-suite PERF_ARGS="--concurrent --variants gpu --streams 4"`
  runs all 7 Metro pipelines on the GPU with 4 streams each: 28 streams in one job.
  The choice applies to every pipeline in the run. To mix devices (for example Smart NVR on
  the NPU and Smart Parking on the GPU), write a suite file for it, as in the first example.
  A separate choice for each pipeline at run time is not part of this design (D23).

**Pipelines left out.** A pipeline that has no match for the choice is left out of the run,
and the run says so. Example: Metro with `npu` and `4`:

| Pipeline                                                         | In the run?                        |
| ---------------------------------------------------------------- | ---------------------------------- |
| smart-nvr, smart-parking, motion-detection, human-pose-detection | Yes, NPU, 4 streams each           |
| simple-nvr, license-plate-recognition, segmentation              | No: "not included: no npu variant" |

Rules:

- **The choice must be complete.** After the choice, every pipeline in the run must have
  exactly one variant and one stream count. If not, the run is refused and the message says
  what is missing. Example: Metro with only `--variants gpu` and no `--streams` leaves
  smart-nvr on GPU with 1, 4, 8 and 12 streams. That is four options for one pipeline, but a
  concurrent run can run it only once, so the server answers: "choose one stream count:
  smart-nvr, simple-nvr, … have 1, 4, 8, 12". The same happens with `--streams 1,4` (two
  counts).
- In the UI this cannot happen: each drop-down takes one value, and Run stays disabled until
  every drop-down that the suite needs is filled.
- If no pipeline is left, the run is refused.
- If the variant or the device of an included pipeline is missing on the machine (for
  example no NPU, or a host whose GPU variant has another id, such as `gpu-wsl` on WSL), the
  whole run is `skipped`, with the reason. A concurrent run never runs with only some of the
  pipelines it was meant to run.

### 4.3 How a concurrent run works

A concurrent run is **one performance job**, with one entry per pipeline. All streams start
together, are measured together for the max runtime, and stop together.

Example: the Handheld-like suite above, with a 120 s max runtime.

```text
t = 0       start 5 streams (4 × smart-nvr on NPU, 1 × alerting-vlm on GPU), load models
t ≈ 20 s    every stream has shown its first frame → the measurement starts
            (the first 5 s are warmup and are not counted)
t ≈ 140 s   the measurement ends, the streams are stopped, the results are saved
```

**Why not separate jobs running in parallel?**

- The jobs would start at different moments and fight for the GPU and NPU unpredictably.
- Power and device usage are measured for the whole machine. They cannot be split between
  jobs that run at the same time.

### 4.4 What is measured

- **For each pipeline:** total FPS, FPS per stream, FPS of the slowest stream, and frame
  latency (average, minimum, maximum). How: FPS from the job status (§6.1), latency from the
  samples of each pipeline's streams (§6.7).
- **For the whole run:** CPU, GPU, NPU, media engine and memory usage, and package power.

Example result:

| Pipeline       | Variant | Streams | FPS per stream | Slowest stream FPS | Latency avg                      |
| -------------- | ------- | ------- | -------------- | ------------------ | -------------------------------- |
| smart-nvr      | NPU     | 4       | 27.1           | 26.4               | 38 ms                            |
| alerting-vlm   | GPU     | 1       | 0.9            | 0.9                | 910 ms                           |
| *whole device* |         |         |                |                    | power 14.6 W, GPU 71 %, NPU 64 % |

### 4.5 Pass or fail

A concurrent run is `completed` (passed) when:

1. the performance job ended as `COMPLETED`, after running for the whole max runtime, and
1. every stream processed frames (slowest stream FPS > 0).

Otherwise it is `failed`.

Why these two conditions: a job that ends before the max runtime has crashed or stalled; and
a stream at 0 FPS means its pipeline got no share of the device, so the device did not carry
the mix.

What the runner already does: it fails the whole job when any stream passes no frames for
120 s (`inactivity_timeout`), counted from the moment the streams start, so model loading
counts too ([`dlsps2_runner.py`](../../../dlsps2_runner.py#L1541),
[line 1634](../../../dlsps2_runner.py#L1634)). So in practice a starved stream ends the job
as `FAILED` before the max runtime, and condition 2 is only a cheap guard. A run that fails
this way has no FPS for any pipeline: the report shows the runner's error ("No frames from
stream(s) …") and the pipelines that were in the run, without numbers.

Proposal 🔧: a longer first-frame allowance for concurrent runs (for example 300 s until
every stream shows its first frame, then the usual 120 s), so that a VLM that takes long to
load does not fail the run before the measurement starts.

### 4.6 Scores

- **Sequential runs:** unchanged. The CLI gets the same scores as the UI, because the server
  calculates them. When the server marks the suite run `failed`, for example because some
  test cases were skipped, there is no suite score, in the UI and in the CLI alike (§5.2).
- **Concurrent runs:** no score. The score shows "–".

  Calculating one would be easy: call the existing score function with the total FPS. But the
  number would mislead. Today's performance score is the total FPS. In a concurrent run it
  would add, for example, 108 FPS of detection to 0.9 FPS of VLM. That sum hardly moves when
  the VLM becomes twice as slow. A meaningful score needs target values (for example,
  "slowest stream FPS ÷ target FPS" for each pipeline), and we have none yet.

### 4.7 Max runtime

- **Sequential runs:** 30 s per test case, as today, so new UI runs stay comparable with old
  ones.
- **Concurrent runs:** 120 s.
- **For one run:** the CLI setting `--suite-max-runtime` (YAML `benchmark.suite_max_runtime`)
  overrides both. It is unset in the configs delivered with the CLI. UI runs always use their
  default.

Why longer for concurrent runs:

- A VLM that answers about once per second gives only about 25 answers in 30 s.
- Under a power limit the device heats up and slows down, and that takes minutes.

## 5. Running suites

### 5.1 From the UI

- **Sequential runs:** no change.
- **The switch:** the suite page gets "Run all pipelines at once" ✅. When the suite needs a
  choice (§4.2), two drop-downs appear, "Device" and "Streams", and the page lists what will
  run and what is left out before the user clicks Run. Example for Metro, NPU, 4 streams:
  "Will run 4 pipelines with 4 streams each on NPU. Not included: simple-nvr,
  license-plate-recognition, segmentation (no NPU variant)."
- **Run history:** concurrent runs started from the UI appear in the suite's run history,
  next to its sequential runs, with:
  - a "Concurrent" badge,
  - the chosen device and stream count,
  - "–" in the score column
    ([`BenchmarkSuiteRunsTable.tsx`](../../../../ui/src/features/benchmarks/BenchmarkSuiteRunsTable.tsx#L124)).
- **Run details of a concurrent run:** the same table as for a sequential run, with one row
  per pipeline; the whole-device numbers shown once (as in the example in §4.4); and the
  pipelines that were left out.
- **CSV export:** one row per pipeline.
- Runs started from the CLI never appear here. They produce only the CLI report files.

Where the UI changes:

- The switch, the drop-downs and the "will run / not included" list go next to the Run button
  ([`RunBenchmarkButton.tsx`](../../../../ui/src/features/benchmarks/RunBenchmarkButton.tsx)).
  The page fills the drop-downs from the suite it already loads (`GET /benchmarks/{slug}`).
- The badge and the chosen device and stream count go into the run history table
  ([`BenchmarkSuiteRunsTable.tsx`](../../../../ui/src/features/benchmarks/BenchmarkSuiteRunsTable.tsx)).
- The run details page ([`BenchmarkRunDetail.tsx`](../../../../ui/src/pages/BenchmarkRunDetail.tsx))
  keeps its table
  ([`BenchmarkSuiteRunDetailsTable.tsx`](../../../../ui/src/features/benchmarks/BenchmarkSuiteRunDetailsTable.tsx))
  for concurrent runs too: a concurrent run is saved as one workload with one test case per
  pipeline (§6.6). For a concurrent run the table shows the whole-device numbers once instead
  of in every row, lists the pipelines left out, and hides "Cancel test" (§6.6).
- The CSV export (`GET /benchmarks/{slug}/run/{run_id}/csv`,
  [`benchmarks.py`](../../../api/routes/benchmarks.py#L447)) writes one row per pipeline for
  a concurrent run.

### 5.2 From the CLI

```bash
# sequential runs, as in the UI
make test-performance PERF_SUITES=metro-suite
make test-performance PERF_SUITES=metro-suite,retail-suite
make test-performance PERF_SUITES='*' PERF_ARGS="--dry-run"

# concurrent runs
make test-performance PERF_SUITES=handheld-4-cameras PERF_ARGS="--concurrent"
make test-performance PERF_SUITES=metro-suite PERF_ARGS="--concurrent --variants gpu --streams 4"
```

Suite mode works like pipeline mode: the CLI runs pytest, and each result is a pytest test.
For each suite, one after another:

1. At collection, the CLI reads the suite from ViPPET (`GET /benchmarks/{slug}`), applies the
   command-line filters and builds the tests, the same way pipeline mode builds its matrix:
   - a sequential run gives one test per test case, for example
     `metro-suite[smart-nvr-gpu-x8]`;
   - a concurrent run gives **one** test for the whole run, for example
     `handheld-4-cameras[concurrent]`. All its pipelines still run at the same time in one
     job; the per-pipeline numbers and the pipelines left out go into the report.

   The usual model and video checks run for the suite's pipelines.
1. A session fixture for the suite asks ViPPET to run it **without saving it**:
   `POST /benchmarks/{slug}/run` with `{"store_results": false}`, plus the mode and the
   filter if given. It prints the job id. In teardown it stops the run if it is still going,
   so Ctrl-C or a crash of the session also stops the run on the server.
1. In a sequential run each test waits for its own test case result, so the tests finish in
   the order the server runs them and pytest shows the progress as usual. In a concurrent run
   the one test waits for the job to end.
1. When the suite ends, the fixture fetches the result tree and the report is written.

Ctrl-C stops the run on the server and writes a report of what had finished. If ViPPET is
busy with another run, the CLI says what is running and stops (§5.5).

**Skipped test cases.** The server skips a test case whose variant or device is missing on
the host, for example NPU tests on a machine without an NPU, or `gpu` tests on WSL, where the
GPU variant is `gpu-wsl`
([`benchmark_manager.py`](../../../managers/benchmark_manager.py#L681)). The CLI turns each
one into a pytest skip, as pipeline mode does for cases whose device is missing, so a run with
only skips exits with 0.

Today's server rule still applies to the suite: a skipped test case makes its workload
`failed` ([`benchmark_manager.py`](../../../managers/benchmark_manager.py#L416)), and a failed
workload makes the suite run `failed`, with no suite score
([`benchmark_manager.py`](../../../managers/benchmark_manager.py#L289)). The benchmark job
itself still ends as `COMPLETED`, so the CLI takes the suite's status from the suite run in
the result tree, not from the job state. The report shows this verdict, and a hint: on a host
without that device, run with `--skip-variants npu`. That is a partial run, and its suite
score covers only what ran.

#### Options in suite mode

| Option                                                                                   | In suite mode                                                                                                                                          |
| ---------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--suites` (YAML `benchmark.suites`, Makefile `PERF_SUITES`)                             | Suite slugs, comma-separated, or `'*'` for all                                                                                                         |
| `--concurrent` (YAML `benchmark.concurrent`)                                             | Run each suite with all its pipelines at once                                                                                                          |
| `--suite-max-runtime` (YAML `benchmark.suite_max_runtime`, env `PERF_SUITE_MAX_RUNTIME`) | Overrides the max runtime of every job of the suite. Unset by default. When set, the report says "not comparable to UI".                               |
| `--max-runtime`                                                                          | An error in suite mode (exit code 2): "in suite mode use --suite-max-runtime"                                                                          |
| `--power-limit-w`                                                                        | Optional (proposal): the power limit set on the device before the run (§5.4)                                                                           |
| `--dry-run`                                                                              | Lists the suites, what each would run (and leave out), and an estimated duration. Starts nothing.                                                      |
| `--pipelines`, `--variants`, `--skip-pipelines`, `--skip-variants`, `--streams`          | Command line only: run only part of a suite, or make the choice of a concurrent run (§4.2). The same keys in the YAML config do not apply (see below). |
| `--formats`, `--report-only`, `--base-url`, model and video options                      | As today                                                                                                                                               |

#### Pipelines or suites, not both ✅

One CLI run runs either the pipeline matrix, as today (no `--suites`), or suites
(`--suites`). Never both. In suite mode:

- the filter options count only when given on the command line;
- the pipeline-only settings in the YAML config do not apply: the matrix keys
  (`benchmark.pipelines`, `benchmark.variants`, `benchmark.stream_counts`,
  `benchmark.filters.skip_pipelines`, `benchmark.filters.skip_variants`) and the execution
  keys (`benchmark.execution.max_runtime`, `benchmark.execution.max_retries`,
  `benchmark.execution.retry_delay_seconds`, `benchmark.execution.output_mode`).

They are not dropped silently. At the start of the run the CLI prints one block, in the
console and in the log, next to where pipeline mode prints its matrix. It names each key it
does not use and what to use instead, for example "benchmark.execution.max_runtime (30): not
used for suites, use --suite-max-runtime". It is not a warning, because the delivered configs
always set these keys.

Why: the config files delivered with the CLI ([`default.yaml`](../config/default.yaml),
[`quick.yaml`](../config/quick.yaml), [`full.yaml`](../config/full.yaml)) all set
`pipelines: "*"`, variants and stream counts for the pipeline matrix, and `default.yaml` and
`quick.yaml` set `max_runtime` to 30 s and 10 s. If they counted, every suite run would
silently be cut down to those values, and a concurrent run would last 30 s instead of 120 s.
Retries do not apply because the server runs the test cases, and the server always runs
suites with output disabled.

This keeps decision D2 of the [first design](benchmark-suites-design.md), with one change:
`--pipelines` and `--streams` with `--suites` are no longer an error. They narrow the suite,
like the other filter options.

#### Running part of a suite

Example: `make test-performance PERF_SUITES=metro-suite PERF_ARGS="--variants gpu --streams 1,4"`
runs only the GPU test cases with 1 and 4 streams.

- The existing filter options keep their meaning.
- The CLI sends the filter in the run request. The server builds its list of test cases only
  from those that match, so progress and duration are correct.
- In a sequential run, a filtered run is a "partial run": the report says so, and its suite
  score covers only the selected test cases. UI sequential runs stay whole, so the saved suite
  scores stay comparable.
- In a concurrent run, the filter is the choice of §4.2.
- A filter id that matches nothing in the suite is an error (exit code 4), as in pipeline mode
  today.

#### Exit codes ✅

The same as in pipeline mode ([README](../README.md#exit-codes)), because both modes run
under pytest. Only the busy case is new:

| Exit code | In suite mode                                                                                                                                                                                                                                                                                                      |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `0`       | Every test passed or was skipped                                                                                                                                                                                                                                                                                   |
| `1`       | At least one test case or concurrent run failed                                                                                                                                                                                                                                                                    |
| `2`       | Invalid config or flag, including `--max-runtime` in suite mode; ViPPET unreachable, not ready, or **busy** (409), reported like a preflight failure: "ViPPET is busy: metro-suite started from the UI, test case 3 of 72"; Ctrl-C during the run (pytest's "interrupted"), after the run on the server is stopped |
| `4`       | A filter id matches nothing in the suite                                                                                                                                                                                                                                                                           |
| `130`     | Ctrl-C at the model installation or video download prompt, as today                                                                                                                                                                                                                                                |

Other exit codes come from pytest itself, as today. Why: a script or a CI job can then tell a
failed device from a wrong command without reading the report.

### 5.3 The CLI report

The same files in the same folder as today: `results/bench_YYYYMMDD_HHMMSS/` with `.json`,
`.csv`, `.html` and `.log`.

- **Numbers:** FPS, latency, the server's usage and power figures, and the scores come from
  the server. They are the same numbers the UI would show for the same run. As today, the CLI
  also samples metrics-manager itself during the run
  ([`hw_monitor.py`](../perf_helpers/hw_monitor.py)), for the timeline charts and for the
  existing hardware columns of the CSV.
- **HTML:** one section per suite.
  - Sequential run: one table per pipeline, with variants as rows, stream counts as columns,
    and FPS per stream in each cell, plus the scores.
  - Concurrent run: one table as in §4.4, and the pipelines that were left out. If the run
    failed, the runner's error instead of the numbers (§4.5).
- **CSV:** the existing columns keep their positions and their meaning
  ([`reporters.py`](../perf_helpers/reporters.py#L65)). `total_fps` and `per_stream_fps` come
  from the server; the hardware columns (`cpu_util_pct_*`, `gpu_*`, `npu_*`,
  `pkg_power_w_*`, …) come from the CLI's own samples, as today. New server columns are added
  at the end: `suite`, `mode`, `min_stream_fps`, `latency_avg_ms`, `latency_min_ms`,
  `latency_max_ms`, `server_cpu_usage`, `server_gpu_usage`, `server_npu_usage`,
  `server_media_usage`, `server_power_w`, `score_performance`, `score_efficiency` and
  `score_total`. The `server_*` columns are the ones to compare with the UI. Illustrative
  rows, with most columns left out (`…`):

```csv
pipeline_id,variant_id,streams,status,total_fps,per_stream_fps,…,pkg_power_w_avg,…,suite,mode,min_stream_fps,latency_avg_ms,…,server_power_w,…,score_total
smart-nvr,gpu,8,completed,249.6,31.2,…,25.1,…,metro-suite,sequential,30.4,41,…,24.8,…,52.6
smart-nvr,npu,4,completed,108.4,27.1,…,14.9,…,handheld-4-cameras,concurrent,26.4,38,…,14.6,…,
alerting-vlm,gpu,1,completed,0.9,0.9,…,14.9,…,handheld-4-cameras,concurrent,0.9,910,…,14.6,…,
```

### 5.4 Power limit (optional, proposal) 🔧

A proposal: an **optional** parameter for suite runs. Without it, nothing changes.

**Why a CLI option.** ViPPET can neither set the limit (that needs root rights) nor read it
today. So the person who runs the suite can declare it with `--power-limit-w`, and the CLI does
two cheap things with it: it writes it into the report, and it warns when the measured power
shows the limit was probably not applied. No server change: the CLI compares the declared
value with the package power the server already measures.

- The limit is set on the device **before** the run, for example with a power profile
  (15 W). ViPPET does not set it: that needs root rights and a privileged container.
- `--power-limit-w 15` writes the declared limit into the report, next to the measured
  average package power.
- If the measured power is more than 10 % above the limit, the report warns "power limit
  probably not applied". It is a warning, not a failure.
- The limit is a run option, not a suite setting, because the same suite can be run at
  15 W and at 25 W.
- In the UI: maybe later.

### 5.5 One run at a time, and who stops it ✅

| Situation                                                                                                                     | What happens                                                                                                                                                                                            |
| ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A UI run is going on, the CLI starts a suite                                                                                  | Refused, HTTP 409. The CLI prints "ViPPET is busy: metro-suite started from the UI, test case 3 of 72" and exits with code 2.                                                                           |
| A CLI run is going on, a UI user clicks Run (any suite, or a performance or density test), or creates or validates a pipeline | Refused, HTTP 409. The message says that a suite is running from the command line (§6.3, §6.4).                                                                                                         |
| Stopping a UI run                                                                                                             | From the UI, as today.                                                                                                                                                                                  |
| Stopping a CLI run                                                                                                            | From the CLI (Ctrl-C, which stops the server run before pytest exits), or with a direct HTTP request (`DELETE /jobs/tests/benchmark/{job_id}`, job id printed by the CLI). The UI has no button for it. |

This needs one server change, because today suites do not take the execution lock (§3):
a suite run holds it from start to end (§6.3).

### 5.6 UI and CLI compared

|                                                          | UI                                      | CLI                                              |
| -------------------------------------------------------- | --------------------------------------- | ------------------------------------------------ |
| Who runs the jobs                                        | ViPPET server                           | ViPPET server (the same code)                    |
| Sequential and concurrent runs                           | Yes                                     | Yes                                              |
| Saved in the run history                                 | Yes                                     | No                                               |
| Output                                                   | UI pages + CSV export                   | JSON, CSV, HTML and log files                    |
| Numbers and scores                                       | Calculated by the server                | The same                                         |
| Choice for a concurrent run                              | Two drop-downs: device and stream count | Filter options                                   |
| Run only part of a sequential run                        | No                                      | Filter options                                   |
| Max runtime override                                     | No                                      | `--suite-max-runtime`                            |
| Power limit written in the report, with a warning (§5.4) | No                                      | `--power-limit-w`                                |
| Who can stop a run                                       | The UI (its own runs)                   | The CLI (its own runs), or a direct HTTP request |
| Offers to download missing models and videos             | No                                      | Yes, as today                                    |

## 6. Server changes (for developers)

### 6.1 FPS for each pipeline in the performance job status 🔧

**Why.** A concurrent run shows FPS for each pipeline (§4.4), and its pass rule needs the
slowest stream of each (§4.5). Today the job status has `total_fps`, `per_stream_fps` and
`min_stream_fps` only for the whole job
([`TestsJobStatus`](../../../api/api_schemas.py#L2229)). In a concurrent job they mix the
pipelines: 4 smart-nvr streams at 27.1 FPS and 1 VLM stream at 0.9 FPS give a total of
109.3 FPS and an average of 21.9 FPS per stream, a number that describes neither pipeline.
The benchmark engine reads its results from this status, through the dict that
[`_build_performance_execution_result`](../../../managers/tests_manager.py#L973) builds from
it. Today that dict carries only `total_fps` and `metrics`
([`benchmark_manager.py`](../../../managers/benchmark_manager.py#L752)), so the numbers for
each pipeline must be in the status and in that dict.

**How.**
The job status already has `streams_per_pipeline`
([`PipelineStreamSpec`](../../../api/api_schemas.py#L1153)): one entry per pipeline, with
its `id` and `streams_ids`. The `streams_ids` are also the keys of
`latency_tracer_metrics`. We add three optional fields to each entry:

```json
"streams_per_pipeline": [
  { "id": "/pipelines/smart-nvr/variants/npu", "streams": 4,
    "streams_ids": ["…", "…", "…", "…"],
    "total_fps": 108.4, "per_stream_fps": 27.1, "min_stream_fps": 26.4 },
  { "id": "/pipelines/alerting-vlm/variants/gpu", "streams": 1,
    "streams_ids": ["…"],
    "total_fps": 0.9, "per_stream_fps": 0.9, "min_stream_fps": 0.9 }
]
```

- The runner already has the FPS of every stream (`stream_fps`). `TestsManager`
  ([`tests_manager.py`](../../../managers/tests_manager.py#L776)) groups it by `streams_ids`.
- `_build_performance_execution_result` passes `streams_per_pipeline` on to the benchmark
  engine.
- No breaking change: the fields are new and `null` while the job runs.
- The UI Performance page can use them to show FPS for each pipeline.

### 6.2 Run options and results 🔧

- `POST /benchmarks/{slug}/run`
  ([`benchmarks.py`](../../../api/routes/benchmarks.py#L309)) gets an optional body:

  ```json
  { "store_results": false, "mode": "concurrent", "max_runtime": 300,
    "filter": { "variants": ["gpu"], "streams": [4] } }
  ```

  - No body: as today (sequential, stored, 30 s). The UI's sequential runs keep sending no
    body, so they do not change.
  - `mode`: `sequential` (default) or `concurrent`.
  - `max_runtime`: 10–3600 s.
  - `filter`: accepted for unstored runs (the CLI), and for stored concurrent runs (the UI
    drop-downs, one variant and one stream count). A stored sequential run with a filter is
    refused (422), so saved scores stay comparable.
  - A concurrent run whose choice is ambiguous, or leaves no pipeline, is refused (422) with
    the reason (§4.2).
  - Busy: 409 error (§6.3).
  - In this design only the CLI sends `"store_results": false`.
- New `GET /jobs/tests/benchmark/{job_id}/results`. Why: today results are read from the
  database by run id (`GET /benchmarks/{slug}/run/{run_id}`,
  [`benchmarks.py`](../../../api/routes/benchmarks.py#L690)). An unstored run has no database
  rows and no run id, so the CLI needs another way to get its results. What: the result tree,
  for stored and unstored runs alike. Suite → test cases (sequential) or the concurrent run with its pipelines and
  the pipelines left out, each with status, skip reason, FPS, usage, power, latency and scores.
- **Where the results of a CLI run live**: only in the server's memory, inside the benchmark
  job, next to its status. Job statuses already live there today
  ([`BenchmarkManager.jobs`](../../../managers/benchmark_manager.py#L94)), until ViPPET
  restarts. The CLI fetches the tree once, when the run ends, and writes the report files.
  **The report files are the only copy that lasts.** No database rows, no files on the
  server. A tree is a few kilobytes even for the 72 test cases of Metro.
- `suite_run_id` in [`BenchmarkJobStatus`](../../../api/api_schemas.py#L1975) and
  `BenchmarkJobSummary` becomes nullable: `null` when the run is not stored, because there
  is no suite run row to point to. New fields: `mode`, and `cli_owned` (true when the run is
  not stored), so the UI can tell CLI runs apart (§6.4).

### 6.3 One run at a time 🔧

**Why.** The rule of §5.5 (one run at a time, 409 for the other side) is not true today:
suites do not take the execution lock (§3), and only the UI prevents a second suite. A CLI
does not go through the UI, so the server must enforce the rule.

**How.**

- `start_suite` takes the lock of the
  [`ExecutionCoordinator`](../../../managers/execution_coordinator.py#L61) before it creates
  anything, and holds it until the suite ends, is stopped or fails. If the lock is taken, the
  route answers 409 with the running job, as the performance tests do
  ([`tests.py`](../../../api/routes/tests.py#L169)).
- The suite takes the lock with the job kind `benchmark`, or `benchmark (command line)` for a
  run that is not stored. The 409 text already names the holder: `Only one job can be run at
  the same time. Running job: {kind} ({id}).`
  ([`execution_coordinator.py`](../../../managers/execution_coordinator.py#L23)). So every
  refused start says that a command-line suite is running, with no change to the UI pages,
  which show the server's message.
- The suite's own test cases are performance jobs. A performance job started the usual way
  asks for the lock, so it would be refused, because its own suite holds the lock. It is not
  refused: the suite starts its jobs through a separate entry point,
  [`test_performance_sync`](../../../managers/tests_manager.py#L408), which does not ask for
  the lock. So this part needs no change. (Today this same detail lets other jobs start in the
  middle of a suite: nobody holds the lock while a suite runs.)
- So, while any suite runs, every other job (another suite, a performance, density,
  validation or optimization job) gets 409, and the other way round. Validation also runs
  when a pipeline is created or validated in the UI
  ([`pipelines.py`](../../../api/routes/pipelines.py#L286),
  [line 769](../../../api/routes/pipelines.py#L769)).

### 6.4 What the UI shows during a CLI run

A CLI run is a normal benchmark job on the server, only not stored. So the UI already sees it
in the job list ([`GET /jobs/tests/benchmark/status`](../../../api/routes/jobs.py#L1051)),
which the suite page polls every 2 s
([`RunBenchmarkButton.tsx`](../../../../ui/src/features/benchmarks/RunBenchmarkButton.tsx#L40)).
Each job of the run is also an ordinary performance job, so it shows on the Jobs page
([`Jobs.tsx`](../../../../ui/src/pages/Jobs.tsx#L47)).

What would happen without UI changes, while `metro-suite` runs from the CLI:

| UI place                                                         | Behaviour                                                     | Problem                                                                               |
| ---------------------------------------------------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Metro suite page                                                 | Progress bar and **Stop**, as if a UI user had started it     | Stop cancels someone's CLI run                                                        |
| Other suite pages                                                | "Run" disabled: "another suite is running"                    | Does not say it is a CLI run                                                          |
| Jobs page                                                        | The current job is listed as a performance job, with **Stop** | Stop breaks the CLI run                                                               |
| Performance and Density pages, creating or validating a pipeline | Start refused with 409 (after §6.3)                           | Today's message names a job kind and id, not that the run comes from the command line |

The UI shows the CLI run so that the reason is obvious, and has no button to stop it:

| UI place                                                         | New behaviour                                                                                                                                                    |
| ---------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Every suite page                                                 | A banner: "metro-suite is running from the command line (test case 3 of 72). Its results are not saved in ViPPET. It can be stopped only from the command line." |
| Metro suite page                                                 | Progress bar as today; no Stop button                                                                                                                            |
| Jobs page                                                        | The job is labelled "command line"; no Stop button                                                                                                               |
| Performance and Density pages, creating or validating a pipeline | No UI change: the server's 409 message names the run, `Running job: benchmark (command line) ({id})` (§6.3)                                                      |

How the UI knows: `cli_owned: true` on the benchmark job (§6.2), and on every performance job
that belongs to it. The server does not refuse a stop request: a CLI run can be stopped by a
direct HTTP request on purpose (§5.5).

The type change is harmless: the UI types are generated from the API
(`ui/src/api/api.generated.ts`), so `suite_run_id: number` becomes `number | null`. No UI code
reads `suite_run_id` of a benchmark job. The only UI use of `suite_run_id`
([`BenchmarkRunTestDetail.tsx`](../../../../ui/src/pages/BenchmarkRunTestDetail.tsx#L179))
reads it from a stored test case run, which keeps its non-null value.

### 6.5 One engine, two outputs 🔧

**Why.** An unstored (CLI) run must not write to the database, but it needs the same
statuses and scores as a stored one, so that the UI and the CLI agree. Today
[`BenchmarkManager._execute_benchmark_plan`](../../../managers/benchmark_manager.py#L618)
runs the test cases and writes to the database in the same loop, and the statuses and scores
are calculated from the database rows. So the loop cannot run without the database.

**How.** We split it:

```text
read suite ─► list of jobs to run ─► run each job ─► result tree (in memory)
                                                      └─ only if store_results: write it to the DB
```

- A job to run is a list of (pipeline, variant, streams). A sequential run makes one job per
  test case, each with one entry. A concurrent run makes one job with one entry per included
  pipeline.
- The status rules (for example "a workload with a skipped test case is failed") and the
  scores become plain functions that work on the result tree. Both outputs use them.

This is the only preparation for merging benchmarks and performance tests into one
component. Nothing more is planned now.

### 6.6 Database for concurrent runs ✅

**Why.** Concurrent runs started from the UI are saved in the run history (§5.1).

**How: reuse the existing tables.** Suite files and seeding do not change. A concurrent run is
saved like a sequential run in which each workload has exactly one test case run:

- one suite run, with the new column `mode` set to `concurrent`;
- for each included pipeline, one workload run and one test case run. The test case run
  points to the test case that matches the choice, which the suite already has. Example:
  Metro with `gpu` and 4 streams uses the existing test case "smart-nvr, gpu, 4 streams".

The existing columns of a test case run already hold what a concurrent run measures for each
pipeline: status, `total_fps`, `per_stream_fps` and latency
([`orm_models.py`](../../../orm_models.py#L126)).

Schema changes, in one Alembic migration
(`make db-migration NAME="concurrent benchmark runs"`), which ViPPET applies at startup:

| Change                                                                                                | Why                                                                                                                                                                                                                                                             |
| ----------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `benchmark_suite_runs.mode`: `sequential` (default, also for existing rows) or `concurrent`           | The UI and the API must tell the two kinds of run apart.                                                                                                                                                                                                        |
| `benchmark_test_case_runs.job_id`: no longer unique; the unique constraint becomes a non-unique index | All pipelines of a concurrent run share one performance job. Nothing in the server looks test case runs up by `job_id`. Today the unique constraint is the column's only index ([`orm_models.py`](../../../orm_models.py#L162)), so the migration must add one. |
| `benchmark_test_case_runs.min_stream_fps`: new, may be empty (optional)                               | The slowest stream FPS shown in §4.4; filled for sequential runs too. Without it the UI does not show it; pass or fail is stored anyway.                                                                                                                        |

Not stored, because it can be read from the rows:

- the chosen device and stream count: the variant and stream count of the test case runs;
- the pipelines left out: the suite's workloads that have no workload run in this suite run;
- the max runtime: it follows from the mode (UI runs use the default, §4.7).

Things to know:

- Whole-machine usage and power are written into every test case run of the run, with the
  same values. Each row is correct (it is the device's usage during that job), only repeated.
  The UI shows them once for a concurrent run (§5.1).
- Scores stay empty (§4.6). Statuses use the existing rules: the run is `completed` only when
  every pipeline row is.
- "Cancel test" in the run details stops a test case run's job
  ([`BenchmarkSuiteRunDetailsTable.tsx`](../../../../ui/src/features/benchmarks/BenchmarkSuiteRunDetailsTable.tsx#L412)).
  In a concurrent run that job is shared by all pipelines, so the UI hides the button there.
- API: suite runs get `mode`. No breaking change.

Considered and rejected: new tables for concurrent runs (one row per run, one row per
pipeline). They would need new UI tables and a bigger migration, for no extra information.

### 6.7 Latency for each pipeline 🔧

**Why.** A concurrent run shows latency for each pipeline (§4.4). Today one latency is
calculated from all the streams of the job. In a concurrent run it would mix the VLM's
~900 ms with smart-nvr's ~40 ms, a number that describes neither.

**How.**
Checked in the code: every latency sample that ViPPET sends to metrics-manager carries two
tags, the stream id and the job id ([`_tags`](../../../dlsps2_runner.py#L1017), used at
[line 1207](../../../dlsps2_runner.py#L1207)). The stream id is the same `{source}__{sink}`
value that `streams_ids` lists for each pipeline.

Today [`benchmark_metrics.py`](../../../managers/benchmark_metrics.py#L293) ignores both tags
and pools the samples of all streams. The change:

1. Keep only the samples of the run's own job (`job_id`). This also fixes a known weakness:
   samples left over from earlier jobs can leak into the statistics today
   ([pipeline-performance.md](../../../../docs/user-guide/developer-guide/metrics/pipeline-performance.md)).
1. For each pipeline, keep the samples whose `stream_id` is in its `streams_ids`, and compute
   average, minimum and maximum as today.

Sequential runs get the same numbers as before (one pipeline has all the streams), except
that leftover samples from other jobs no longer count.

Checked on a real run: in metrics-manager's `/metrics/stream`, the `pipeline_latency_avg_ms`,
`pipeline_latency_min_ms` and `pipeline_latency_max_ms` events carry the labels `job_id` (the
id of the job) and `stream_id` (the values listed in `streams_ids`, for example
`src_p0_s0_0_0__sink_p0_s0_0_0`), for every pipeline of a two-pipeline job.

## 7. CLI changes (for developers)

- **Settings:** `--suites` / `benchmark.suites`, `--concurrent` / `benchmark.concurrent`,
  `--suite-max-runtime` / `benchmark.suite_max_runtime` / `PERF_SUITE_MAX_RUNTIME` (unset in
  the delivered configs) and `--power-limit-w`. In suite mode the filter options from the
  command line become the run request's `filter`, `--max-runtime` on the command line exits
  with code 2, and the pipeline-only keys from the YAML config are listed in the block printed
  at the start of the run (§5.2). Conflicting options exit with code 2.
- **[Makefile](../../../../Makefile):** pass `$(if $(PERF_SUITES),--suites $(PERF_SUITES))`
  to `perf_helpers.cli`.
- **pytest, as in pipeline mode:** [`conftest.py`](../conftest.py) builds the tests from the
  suites at collection (one per test case of a sequential run, one per concurrent run), and a
  session fixture per suite starts the run on the server, waits for the results and stops the
  run in teardown. A test case the server skips becomes a pytest skip.
- **New module** `perf_helpers/suites.py`, the HTTP side: read a suite, start it with
  `store_results: false`, the mode and the filter, poll, stop it, fetch the result tree. On
  409 the fixture ends the session like a preflight failure (exit code 2) and prints what is
  running.
- **[`reporters.py`](../perf_helpers/reporters.py):** suite sections in JSON and HTML; new CSV
  columns at the end (§5.3).
- **Pipeline mode:** unchanged.

## 8. Answers to the technical questions

| #   | Question                                            | Answer                                                                                                                                                                                                                                                                                                  |
| --- | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| T1  | Key FPS by position in the job or by pipeline id?   | By **pipeline id**, meaning the variant path `/pipelines/{pipeline}/variants/{variant}`: `streams_per_pipeline` is already keyed by it, and the API refuses the same variant path twice in one job. In a concurrent run each pipeline has one variant (§4.2), so the key is unique per pipeline (§6.1). |
| T2  | How to store concurrent runs?                       | In the existing tables: one workload run and one test case run per pipeline, plus a `mode` column, `job_id` no longer unique, and optionally `min_stream_fps`. One Alembic migration (§6.6).                                                                                                            |
| T3  | Latency for each pipeline?                          | Yes. Samples carry the stream id and the job id; filter by job, group by `streams_ids` (§6.7).                                                                                                                                                                                                          |
| T5  | Power warning margin?                               | 10 %. The limit is declared per run (`--power-limit-w`), not in the suite file (§5.4).                                                                                                                                                                                                                  |
| T7  | How long are unstored results kept?                 | As long as the job itself: in server memory, until restart. The CLI report files are the only lasting copy (§6.2).                                                                                                                                                                                      |
| T8  | Is a nullable `suite_run_id` acceptable for the UI? | Yes: no UI code reads it from a benchmark job. The UI shows a running CLI run clearly, without Stop (§6.4).                                                                                                                                                                                             |

## 9. Decisions

| #   | Decision                                                                                                                                                                                                                                                                                                                                                          | Status                                 |
| --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| D1  | A concurrent run is one performance job with all the pipelines (see §4.3).                                                                                                                                                                                                                                                                                        | ✅                                     |
| D2  | No scenarios. Any suite can run sequentially or concurrently; a switch per run chooses, and suite files have no key for it.                                                                                                                                                                                                                                       | ✅                                     |
| D3  | In a concurrent run each pipeline has one variant and one stream count: from the suite file, or chosen with the UI drop-downs or the CLI filters. Pipelines without a match are left out and listed. The rule comes from this design (§4.2); the API alone would accept two variants of one pipeline.                                                             | ✅                                     |
| D4  | The server runs every suite, for the UI and the CLI. Only minimal preparation for one component (§6.5).                                                                                                                                                                                                                                                           | ✅                                     |
| D5  | CLI runs are not stored; the CLI writes report files. UI runs are stored and appear in the run history, also concurrent ones.                                                                                                                                                                                                                                     | ✅                                     |
| D6  | One run at a time: a suite holds the execution lock for its whole duration; the other side gets 409, also for creating or validating a pipeline. The 409 message names a command-line run (job kind `benchmark (command line)`).                                                                                                                                  | ✅ (🔧 how)                            |
| D7  | A run is stopped by whoever started it: UI runs from the UI, CLI runs from the CLI or a direct HTTP request. The UI shows CLI runs without a Stop button.                                                                                                                                                                                                         | ✅                                     |
| D8  | The CLI is for manual, repeatable runs; its exit codes are ready for CI.                                                                                                                                                                                                                                                                                          | ✅                                     |
| D9  | No target values yet. Pass ("functional") = the performance job ended `COMPLETED` after the whole max runtime, and every stream processed frames. The runner already fails a job when a stream passes no frames for 120 s (§4.5).                                                                                                                                 | ✅                                     |
| D10 | Sequential runs keep their scores, also in the CLI. Concurrent runs have no score.                                                                                                                                                                                                                                                                                | ✅                                     |
| D11 | Max runtime: 30 s sequential, 120 s concurrent; only the CLI can override it, with `--suite-max-runtime`.                                                                                                                                                                                                                                                         | ✅                                     |
| D12 | Proposal: an optional `--power-limit-w` for suite runs. The limit is set on the device before the run; the CLI records it and warns. The UI does not, for now.                                                                                                                                                                                                    | 🔧                                     |
| D13 | The CLI can run part of a suite with the existing filter options; stored sequential runs never take a filter.                                                                                                                                                                                                                                                     | ✅                                     |
| D14 | Results of a CLI run live only in the job in server memory; the CLI report files are the only lasting copy.                                                                                                                                                                                                                                                       | ✅                                     |
| D15 | Concurrent runs are stored in the existing tables (one workload run and one test case run per pipeline); one Alembic migration adds `mode`, makes `job_id` non-unique and optionally adds `min_stream_fps`.                                                                                                                                                       | ✅                                     |
| D16 | FPS for each pipeline goes into `streams_per_pipeline`.                                                                                                                                                                                                                                                                                                           | 🔧                                     |
| D17 | Latency for each pipeline: samples filtered by job id and grouped by stream id.                                                                                                                                                                                                                                                                                   | 🔧 (checked in code and on a real run) |
| D18 | Handheld-specific pipelines and suites are not part of this design. Handheld will be the first user of concurrent runs.                                                                                                                                                                                                                                           | ✅                                     |
| D19 | One CLI run runs either the pipeline matrix or suites, never both. In suite mode only command-line filters apply; the pipeline-only YAML keys (the matrix and `benchmark.execution.*`) do not apply, and the CLI lists them at the start of the run. A suite's max runtime has its own setting, `--suite-max-runtime`; `--max-runtime` in suite mode is an error. | ✅                                     |
| D20 | Suite mode runs under pytest, like pipeline mode: one test per test case of a sequential run, one test per concurrent run. The exit codes are those of pipeline mode; a busy ViPPET exits with code 2.                                                                                                                                                            | ✅                                     |
| D21 | A test case the server skips (variant or device missing) is a pytest skip. The report shows the server's suite verdict (`failed`, no suite score) and suggests `--skip-variants`.                                                                                                                                                                                 | ✅                                     |
| D22 | Proposal: a longer first-frame allowance for concurrent runs, so that a slow-loading VLM does not fail the run before the measurement starts (§4.5).                                                                                                                                                                                                              | 🔧                                     |
| D23 | In a concurrent run, a run-time choice (UI drop-downs, CLI filters) applies to every pipeline. Different pipelines on different devices come from a suite file written for it (§4.2); a separate choice for each pipeline at run time may come later.                                                                                                             | ✅                                     |

## 10. Still open

To confirm:

- **With the ViPPET backend owners:** the 🔧 items, in particular the suite holding the
  execution lock (§6.3) and the first-frame allowance for concurrent runs (§4.5).

## 11. Plan

| Step | What                                                                                                                     | Result you can use                                | Depends on              |
| ---- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------- | ----------------------- |
| 1    | FPS for each pipeline in the job status (§6.1)                                                                           | The UI Performance page can show FPS per pipeline | –                       |
| 2    | Server: execution lock for suites, one engine with a result tree, run options, results endpoint, `cli_owned` (§6.2–§6.5) | A second suite is refused with 409                | –                       |
| 3    | CLI suite mode under pytest, sequential runs (§5.2, §5.3, §7); UI banner and no Stop for CLI runs (§6.4)                 | `make test-performance PERF_SUITES=metro-suite`   | 2                       |
| 4    | Concurrent runs on the server: the choice of §4.2, latency per pipeline, the migration, API (§4, §6.6, §6.7)             | –                                                 | 1, 2, migrations change |
| 5    | Concurrent runs in the UI: switch, drop-downs, run history, run details, CSV (§5.1)                                      | Concurrent runs from the UI                       | 4                       |
| 6    | Concurrent runs in the CLI: `--concurrent`, report section                                                               | Concurrent runs from the CLI                      | 3, 4                    |

## 12. Tests

- **Server unit tests:**
  - FPS grouped by pipeline;
  - the choice of a concurrent run: one match per pipeline, pipelines left out and listed,
    ambiguous choice and empty choice refused;
  - the pass/fail rule;
  - `store_results: false` writes nothing to the database and sets `cli_owned: true` on the
    benchmark job and its performance jobs;
  - filters: matching rules, refused (422) for stored sequential runs, "matches nothing";
  - the execution lock: a second suite, and a performance test or a pipeline validation
    during a suite, get 409; a suite during a performance test gets 409; the 409 message of a
    command-line run names `benchmark (command line)`; the lock is released when a suite ends,
    is stopped or fails;
  - latency: samples of other jobs are ignored, samples are grouped by pipeline;
  - a concurrent run saved from the UI: `mode` is `concurrent`, one workload run and one test
    case run per pipeline, all with the same `job_id`, scores empty;
  - the Alembic migration upgrades a database of the previous release;
  - the results endpoint and stopping;
  - status rules and scores as plain functions give the same results as today for
    sequential runs.
- **CLI unit tests** (`vippet/tests/unit/performance_*_test.py`):
  - `--suites`, `--concurrent`, `--suite-max-runtime` and the filters; `--max-runtime`
    refused in suite mode;
  - the block of pipeline-only YAML keys printed at the start of a suite run;
  - test collection from a suite: one test per test case, one test per concurrent run;
  - test cases skipped by the server become pytest skips;
  - dry run, report sections and CSV columns;
  - exit codes, the busy message (exit code 2), Ctrl-C stops the run on the server;
  - the power warning.
- **UI tests:** the switch and drop-downs, the "will run / not included" list, concurrent runs
  in the run history; a CLI run shows the banner and no Stop, on the suite pages and the Jobs
  page.
- **Acceptance**, on a device with a GPU and an NPU:
  1. `make test-performance PERF_SUITES=manufacturing-suite` writes a report whose numbers
     match a UI run on the same machine, within normal noise. The UI run history does not
     change.
  1. A concurrent run of the same suite and choice, from the UI and from the CLI, gives the
     same pass/fail.
  1. While a suite runs from the CLI, the UI cannot start anything, nor create or validate a
     pipeline, and shows why; and the other way round.

## 13. Later improvements proposition

- Target values for each pipeline (minimum FPS, maximum latency) and a score for concurrent
  runs.
- A different device per pipeline chosen in the UI (today only a suite file can mix devices).
- A sweep: one concurrent run for each device and stream count, to find where the device
  stops coping.
- Max runtime override and power limit in the UI.
- Running only part of a sequential run from the UI.
- Reading the real power limit from the device instead of declaring it.
- Extra load during a concurrent run (speech services, a chat LLM).
- One component for benchmarks and performance tests.

## 14. Risks

- **Long runs.** Metro has 72 test cases: at 30 s plus setup each, that is about an hour. A
  concurrent run takes 120 s plus model loading. `--dry-run` shows an estimate.
- **A suite now blocks everything.** While a suite runs (up to an hour), UI users cannot start
  a performance or density test, and cannot create or validate a pipeline, because validation
  takes the same lock. Today they can, but then both results are distorted.
- **A CLI that is killed keeps the device busy.** Ctrl-C stops the run on the server, but a
  killed CLI does not, and its run goes on to the end. It can be stopped with a direct HTTP
  request using the job id the CLI printed, or by restarting ViPPET.
- **Unstored results live in memory.** If ViPPET restarts during a CLI run, the results of
  that suite are lost.
- **Overloaded concurrent runs.** Metro on GPU with 12 streams is 84 streams at once; it will
  likely fail. That is a valid answer ("not functional"), but the report then has no FPS for
  any pipeline, only the runner's error (§4.5).
- **Slow model loading in a concurrent run.** The runner fails a job when a stream passes no
  frames for 120 s from the start, so a VLM that needs longer to load fails the run before
  the measurement starts (§4.5). D22 proposes a longer allowance.
- **Shared GPU.** Results depend on driver and model versions. The report records the
  ViPPET version and the devices.
- **Refactoring the shared engine (§6.5) touches the UI path.** Tests compare sequential
  results before and after the change.
- **Latency of sequential runs changes slightly**, because samples of other jobs no longer
  count (§6.7). The release notes say so.
