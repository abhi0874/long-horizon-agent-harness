# Troubleshooting

| Symptom | Local check or recovery |
| --- | --- |
| Wrong Python or lock mismatch | Run `uv run --locked python --version` and `uv lock --check` from the checkout. Install the interpreter selected in `.python-version` and sync from the committed lockfile. |
| Ollama unavailable | Check `curl --noproxy '*' -fsS http://127.0.0.1:11439/api/version` and verify the cached tag and API digest at `/api/tags`. Use the dedicated context and cloud settings in the README. The adapter rejects an unavailable or mismatched pinned model. |
| Run directory rejected or busy | Use a private directory owned by the current user on a trusted local filesystem. Check for an active executor and keep its lock inode intact. Once execution stops, inspect `harness status` and use `harness resume` for eligible interrupted work. |
| Pending approval or uncertain effect | Inspect the exact operation via `harness status`. Use the displayed ID to approve or deny a pending action. An uncertain external effect may need operator inspection and cancellation. |
| Docker unavailable or grading fails | Check Docker Desktop, the socket at `~/.docker/run/docker.sock`, and the pinned image in the [sandbox guide](tools-and-sandbox.md). Inspect the trial's reported validator and termination reasons. Run Docker checks separately from local inference if the host is under load. |
| Context or budget exhausted | Inspect durable task status and budget counters. Preserve the run and consider a narrower fresh task within its supported scope. An existing run retains its original limits. |
| Replay divergence | Preserve the original run. Review the reported sequence, recorded policy and source blobs. Missing or redacted indispensable inputs can prevent replay. |
| Public research source unavailable | Check the recorded denial, timeout, rate limit or HTTP status. Use frozen corpora for reproducible offline grading. [Research policy](research.md) |

Commands in this table assume the locked environment. Prefix local CLI commands with `uv run --locked`.
