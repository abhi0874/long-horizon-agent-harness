# Horizon v1.1.0 release preparation

The approved Milestone 4 archive contained 237 files and matched SHA-256 `82d586636c4f1d9805159a5ba3ac9abb59c3c059e56a9bd915c1e48c4dbb1677`. Before release changes, the intended publication tree matched all archive entries byte for byte.

| Publication paths | Change since independent review |
| --- | --- |
| [pyproject.toml](../pyproject.toml), [uv.lock](../uv.lock) | Set the Python distribution version to 1.1.0 and describe the Horizon interface in the package metadata. The dependency graph retains the reviewed versions. |
| [package.json](../frontend/package.json), [package-lock.json](../frontend/package-lock.json) | Set the private frontend package version to 1.1.0. The dependency graph retains the reviewed versions. |
| [web/api.py](../src/long_horizon_agent_harness/web/api.py), [openapi-v1.json](openapi-v1.json) | Read the OpenAPI product version from the installed distribution. The contract continues to use `/api/v1`. |
| [Operations guide](operations.md) | Update the example wheel filename and build version. |
| This record | Document the release-only differences and link to the reviewed evidence. |

The [Milestone 4 checkpoint](milestone-4-checkpoint.md) records the qualified host, local workflows, browser coverage, Safari WebDriver timeout and VoiceOver limits. The [experiments](experiment-results.md) and [compaction ablation](context-ablation-results.md) preserve the original failures, tuning disclosure and measured costs.
