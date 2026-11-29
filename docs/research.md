# Host-side research tools

The registry exposes four read-only tools. Give a run its own `Research(credentials, scope=..., denied_networks=..., denied_hosts=...)` and pass it to `Registry` with the tool names allowed for that run. With no research service, the registry omits these definitions. Docker keeps its existing network isolation.

| Tool | Accepted input | Observation |
| --- | --- | --- |
| `search_wikipedia` | Search terms, optional limit | English Wikipedia page titles and article URLs from the MediaWiki Action API |
| `search_arxiv` | Search terms, optional limit | arXiv titles, abstract page URLs and bounded summary excerpts from its Atom API |
| `search_github` | Search terms, optional limit | Public repository names, URLs and bounded descriptions from unauthenticated GitHub REST search |
| `fetch_url` | One approved HTTPS URL | Extracted UTF-8 text, final URL and provenance |

Search accepts up to 192 characters and 1–10 hits, with five by default. The adapters construct their own query parameters at fixed endpoints. The tools accept no caller-supplied headers, credentials, proxy, arbitrary query string or alternate API endpoint. Semantic Scholar remains disabled following the Step 0 HTTP 429 and unresolved access and licensing review. Availability and terms can change. [MediaWiki search](https://www.mediawiki.org/wiki/API:Search) · [arXiv API](https://info.arxiv.org/help/api/user-manual.html) · [GitHub repository search](https://docs.github.com/en/rest/search/search#search-repositories)

## Admission and network policy

Validate arguments before reservation. Each dispatch requires the current committed tool intent and a matching manifest, permission and safe-retry classification. A page URL must match an operator-approved exact URL or a directory prefix ending in a slash. The default page scope is empty. Search results do not grant permission to follow their links. Keep prefixes narrow and include deployment-specific internal hostnames and public-numbered internal CIDRs in the deny lists.

For every network hop the host applies the following checks.

1. Canonicalize the URL, require a DNS hostname and HTTPS on port 443, and enforce the origin and path scope. Deny userinfo, IP literals, numeric aliases, control characters, path traversal, ambiguous escapes, fragments and arbitrary query strings.
2. Query the system resolver for the absolute hostname. Validate the complete returned set before opening a socket. Reject mixed answers, special-use and non-public addresses, metadata destinations, IPv6 transition ranges and configured denials. Normalize IPv4-mapped IPv6 addresses.
3. Open a socket to one approved numeric address. Compare the connected address and port with the approved peer before TLS or HTTP. HTTPX and HTTP Core retain the canonical hostname for Host, SNI and certificate verification. Each hop uses a fresh HTTP/1.1 pool and cookie jar. The worker receives an empty environment, runs with Python isolated mode, uses a fixed user agent and sends no authentication. The locked transport uses HTTPX's pool attribute and HTTP Core's socket stream adapter. Recheck both interfaces and the wire-level regression tests on upgrades. [HTTP Core network backends](https://www.encode.io/httpcore/network-backends/)
4. Follow at most three redirects manually. Reapply scope, credentials, DNS, peer and TLS checks to the destination. Reject loops. Search redirects must still match that adapter's exact endpoint.
5. Cap each socket connect/read at three seconds. The smaller of ten seconds, the configured tool timeout and the remaining run deadline covers throttling, DNS, redirects and streaming. The parent can terminate and reap the worker during blocking DNS, a slow stream or HTML extraction. Read only status 200 bodies of the expected media type. The page tool accepts UTF-8 text or HTML, JSON is specific to the two JSON adapters, and Atom XML is specific to arXiv.
6. Request identity transfer encoding and reject every content encoding other than identity before reading the body. The permitted compressed payload size is zero. Enforce 1 MiB on declared and streamed entity bytes. Trafilatura extracts inert text from the decoded HTML in memory. Links, scripts, comments and embedded assets grant no capabilities. Page excerpts are capped at 32,768 characters and carry a truncation flag. Hashes cover the full accepted entity bytes before extraction.

DNS and TLS rely on the host resolver and certificate trust. Operators must account for local routing, VPNs, NAT and public-numbered internal services. A compromised host or trusted dependency is outside this boundary. The transport can refuse a legitimate site that requires compression, cookies, query-bearing redirects, an unsupported URL spelling or an alternate address. A failed IPv6 or IPv4 connection produces a source failure.

## Provenance, retries and retention

Every successful observation carries an explicit untrusted classification, canonical URL, UTC retrieval time, SHA-256 of the source entity and a fetch-log reference. Search provenance identifies the API endpoint. The referenced operation contains the search terms and limit. Hits identify candidate pages. Cite a fetched page when its text is the evidence for a claim.

After dispatch, pass `result.research_record()` to the existing `Repository.settle(..., fields=...)` using the appropriate outcome. This persists the bounded observation or sanitized error in the attempt and the same transaction's audit event. The fetch-log reference is the originating attempt ID. The transport worker suppresses diagnostic logs and returns only allowlisted response fields to the host. Configured literal credentials and recognized credential patterns are removed at the result boundary. Arbitrary personal information and transformed secrets still require the operator's judgment.

The serial run's in-memory LRU retains at most 32 successful observations for five minutes each. Keys are hashes of tool name and arguments. A cache hit preserves the original timestamp, source hash and fetch-log reference. Failed responses and raw HTML/API bodies stay out of the cache. The run store can retain extracted excerpts locally. Review source rights before distributing excerpts.

Uncached requests are spaced by at least six seconds for GitHub's API, three seconds for arXiv's API and one second for other hosts, per service instance. A rate-limit response starts a per-host cooldown. Other sources remain available. A failed dispatch returns a bounded reason and an HTTP status when available. An external retry requires a fresh committed attempt under the repository's retry, step and deadline limits. The transport performs zero automatic retries. Independent processes do not share a quota counter.

## Frozen research evaluations

The version 1 corpus is authored synthetic data with fixed timestamps, three API responses for `research ledger` at limit one, and a matching page with three observations. Its SHA-256 is `cc70193b22368114b28aa4ac2b261c238681f9b30c4c619500b4abfb785efa89`. Load it with `Research.frozen(path, expected_hash, credentials, scope)` and allow the synthetic Wikipedia article path. An exact request match supplies the recorded body and timestamp to the normal extraction and normalization path. A miss or a hash mismatch fails closed. Frozen reads bypass live throttling and TTL caching, so machine speed cannot change which attempt supplies the evidence. [Synthetic fixture](../fixtures/research-v1.json)

Keep acquired response bodies under ignored runtime paths. The reviewed synthetic corpus is the only file admitted by the fixtures-directory Git ignore rule. Routine pytest and CI use fixtures or controlled doubles.

## Public smoke test

On 2026-11-28, four tool intents were independently reserved, dispatched and settled in a temporary SQLite run store. Each settled record matched the returned research record. Search used the public query `sqlite` and a limit of one. The table reports local elapsed dispatch and settlement time. The temporary workspace and database were removed.

| Tool | Observed result | Elapsed | Source SHA-256 |
| --- | --- | ---: | --- |
| Wikipedia | 1 hit | 1.10 s | `18e3c7b309cfabb3ef104e6604aa0f9eedf1d133640896ceadae001031c03c35` |
| arXiv | 1 hit | 0.46 s | `1af6fa16190f2ab54510c779291eb74b6336b14e655ff335ce924231f844c4a6` |
| GitHub | 1 hit | 0.67 s | `daa211c00c4d48a2e45e9f6c2a076fcb64d74bed70b57ced2cd2a0b73e191feb` |
| Page fetch | 156 extracted characters from Example Domain | 0.22 s | `25ddf2c883e0d1958ea971d279a7e4f0fd446724ee3db7db19dadabd4a62e484` |

These observations establish access for this run. Free quotas, availability and future latency remain provider-dependent.
