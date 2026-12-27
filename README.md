# ModelNest Windows compatibility lab

[Workflow](https://github.com/Jerry319711/modelnest-evals/actions/workflows/verify.yml) · [Signed data](https://github.com/Jerry319711/modelnest-catalog) · [Weekly results](reports/)

At 01:17, 07:17, 13:17 and 19:17 UTC, standard public GitHub runners query Hugging Face, ModelScope and selected GitHub releases. No user machine or telemetry participates. Run the same workflow on main to request an extra check. Scheduled starts may be delayed.

* Discovery scans public metadata. A rotating GGUF challenger from selected publishers runs on Windows alongside periodic reference and engine tests. Results expire. A download failure supplies no performance evidence.
* Windows CPU tests use four threads, two short answer checks and three throughput trials. Medians in tokens per second belong to that file, engine, context and runner. These checks do not establish general model quality or GPU speed. Large files remain candidates subject to local hardware filters. An engine challenger must also preserve strict answer quality and stay within 5% of reference latency on the fixed task.
* Strata Control and Basalt run CLI checks. Five native pairings track upstream file sizes and digests. Without NVIDIA inference they remain GPU pending. Unrecognized binaries never become new native installers through this channel.
* An incompatible pair is quarantined on first failure and retired on the second. A pinned artifact mismatch withdraws the pairing immediately. A successful retest permits reentry. Existing local files are untouched.
* Discovery and Windows jobs receive no signing credentials. A separate main-only job validates evidence, signs a seven-day snapshot, publishes it and reads it back. An isolated job archives the first verified snapshot of each ISO week with performance and exclusion history. Match index_sha256 against the corresponding data revision, not necessarily today's index.

The signed ci.scheduler receipt records the latest automated publication. ci.cron tracks native schedule events and ci.clock tracks environment timers separately. A manual retry preserves the receipts. A secondary main-only watchdog uses an environment wait timer of 360 minutes and checks data age before requesting new tests. It queues the next check after a completed wait, and stops if the wait rule is missing. The separate one-minute acceptance timer never requeues itself. The watchdog has no signing credentials. Disable clock.yml to stop the secondary cadence. Scheduled jobs can be delayed or dropped. The client keeps expiry and rollback checks even if no scheduler runs.

Model metadata contributes architecture, attention and memory estimates. The rotation favors new architecture families within a comparable release month. Server probes validate individual control tokens before using a visible-content continuation. Large CPU trials and compatible engines are optional evidence separate from the baseline. The release adapters recognize locked Windows CPU packages from ggml-org/llama.cpp, unslothai/llama.cpp and LostRuins/koboldcpp. A watch entry never authorizes a download or execution.

Run policy tests from this directory with `python -m unittest test_policy` and the Python cryptography package installed. Public test code and data only.
