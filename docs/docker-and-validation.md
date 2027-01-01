# Docker and validation

[Home](../README.md) · [Português (Brasil)](docker-and-validation.pt-BR.md) · [CLI guide](cli.md)

Run the commands from the repository root unless a step specifies another directory.

## Docker demonstration

Install the Docker extra and use a local Linux Docker Engine **28.0.0 or
newer**, with cgroup v2 and built-in seccomp. The Engine must report a
stable version. On Windows, TrialChimp uses Docker Desktop's local Linux
endpoint. Acceptance was tested on Windows x86-64 with Docker Desktop and
Engine 29.10.2. Other platforms are outside the validated environment.

The official HAProxy base is pinned to `3.2.31-trixie` by digest. Rebuild the
trusted images before running the local demonstration. This workflow is
unsuitable for production.

```bash
python -m pip install -e ".[dev,docker]"
python -m trialchimp build-demo --project examples/demo_api
python -m trialchimp check --project examples/demo_api
```

`build-demo` builds the demo and HAProxy images from pinned base digests.
The demo image installs only the wheels pinned by version and hash in
`examples/demo_api/requirements.lock`. The separate `requirements.txt`
provides the dependency ranges for running the demo locally.
`check --project` uses the local images and accepts only the known demo
files. The API is attached only to the session's internal isolated bridge.
HAProxy joins that bridge and a separate frontend bridge. The Engine publishes
one dynamically assigned port, bound to `127.0.0.1`, on HAProxy only.

Both containers run without root, with all capabilities dropped,
`no-new-privileges`, built-in seccomp and a read-only root filesystem. They
have no host bind mounts or Docker socket and use a 16 MiB `/tmp` tmpfs.
The API is limited to 0.5 CPU, 256 MiB of RAM and 64 PIDs. HAProxy is limited
to 0.25 CPU, 64 MiB and 16 PIDs. Neither has additional swap.

HAProxy listens on its frontend interface and forwards to the API's fixed
session address. It preserves the application status, method, origin-form
path, query, body and end-to-end headers. It rejects CONNECT, Upgrade and
absolute-form targets, handles hop-by-hop headers, and reserves
`X-TrialChimp-Origin` to distinguish API responses from proxy responses.
A missing or invalid marker leaves the origin undetermined.
HTTP framing and connection headers can change when the proxy relays a message.
The API sees the proxy's connection as the peer. The HTTP path is unsuitable
for tests of client source addresses or connection persistence.
It neither follows redirects nor retries requests, and closes connections
on both sides after each response. The upstream timeouts are
1 second to connect and 5 seconds of inactivity while waiting for the server.
The proxy accepts at most 32 concurrent connections and emits no access log.

The CLI verifies runtime restrictions and expects an API-origin HTTP 200
within 15 seconds of starting the API container. Each readiness probe is
cancelled after at most 1 second and is shortened to the remaining startup
budget. This is separate from the per-operation HTTPX timeout for `check`.
Both containers run under separate 120-second watchdogs from their own start.
The proxy keeps the frontend route required by Docker port publishing.
IP forwarding is disabled in the proxy namespace and it exposes no
listener to the isolated API network.
Each invocation removes only its own containers and networks, keeping the
built images. An abrupt host process or Engine shutdown can leave stopped
containers and networks. Use `docker ps -a --filter label=org.trialchimp.demo.run`
and `docker network ls --filter label=org.trialchimp.demo.run` to locate them.
Verify the session label and that the session ended before removing its
containers, then its networks, by ID.

The build uses Docker's existing credential configuration. On Windows,
TrialChimp looks for `docker-credential-desktop.exe` in the terminal's
`PATH` and, if needed, in the standard Docker Desktop installation
directories. It adds a discovered directory to the build process only.
If the configured helper remains unavailable, use a terminal where the
helper is accessible to your Docker account and retry.

The direct `check --url` workflow remains available and does not use Docker.

## Testing

Install Pytest and the Docker SDK to collect the development suite. The
unit tests include mocked Docker operations and need no Docker Engine.

```bash
python -m pip install -e ".[dev,docker]"
python -m pip check
python -m pytest -q -m "not http_integration and not docker_e2e"
python -m pip install -r examples/demo_api/requirements.txt
python -m pytest -q -m http_integration
```

Unit tests use a controlled HTTP transport. Integration tests start local
services on loopback and do not contact external services.
To include the Docker acceptance tests, build both images first and set
`TRIALCHIMP_DOCKER_E2E=1` for the pytest process. Missing Docker prerequisites
fail an explicitly enabled run. The host isolation control uses Docker
Desktop's `host.docker.internal` and requires a non-loopback IPv4 address
on the test host to check that the published port is unreachable there.
Run `python -m pytest -q -m docker_e2e` with the opt-in set to select only
Docker E2E. GitHub Actions runs unit and HTTP integration tests on Windows
and Linux. The Docker Desktop isolation checks run separately in the local
acceptance environment.

### Updating the acceptance images

Resolve `requirements.txt` in a clean Linux CPython 3.13 environment matching
the pinned base. From the demo directory, use
`python -m pip install --dry-run --ignore-installed --only-binary=:all: --report resolved.json -r requirements.txt`
to review the resolved versions and wheel hashes. Update the lock with
exact versions and verified wheel hashes for the intended architectures.
For base updates, verify the published version and digest of each official
image before updating its Dockerfile.

When the demo files change, run the following from the repository root and
update `DEMO_DIGEST` with the reviewed fingerprint. The proxy build context
is fingerprinted automatically.

```bash
python -c "from pathlib import Path; from trialchimp.docker_environment import DEMO_FILES, build_context; context, digest = build_context(Path('examples/demo_api'), DEMO_FILES); context.close(); print(digest)"
```

Rebuild both images and run the Docker acceptance suite. Its output reports
the image IDs and installed API versions. Keep them with the acceptance evidence.

## v0.2 acceptance

After installing the development and demo dependencies above, run the complete
suite on Windows PowerShell with the Linux Engine running:

```powershell
docker version --format '{{.Server.Os}} {{.Server.Version}}'
if ($LASTEXITCODE -ne 0) { throw 'Docker Engine unavailable.' }
python -m trialchimp build-demo --project examples/demo_api
if ($LASTEXITCODE -ne 0) { throw 'Demo image build failed.' }
$env:TRIALCHIMP_DOCKER_E2E = '1'
try {
    python -m pytest -q -rs
} finally {
    Remove-Item Env:TRIALCHIMP_DOCKER_E2E
}
```

- The project owner ran the complete suite on Windows x86-64 with Docker
  Desktop and Linux Engine 29.10.2 against commit
  `7fc3ae6fb0bd0c0271cffb833e7bcd9a8918e28d`. **368 passed in 229.22 s**,
  including all **12 Docker E2E**. One POSIX pseudoterminal test was skipped on
  Windows. No TrialChimp session containers or networks remained after the run.
- GitHub Actions passed unit and CLI/HTTP integration tests on Windows and
  Linux for that commit. [CI run](https://github.com/lucasdavii/TrialChimp/actions/runs/53089113185)
- The minimum Engine version is a prerequisite. The Docker acceptance evidence
  applies to the environment above and to the previously pinned HAProxy 3.2.29.
  The update described below applies to the development tree. The report formats were
  verified programmatically and the PDFs were visually reviewed on screen.
  Native Excel and LibreOffice import and physical printing remain unverified.

## HAProxy security update

The [proxy Dockerfile](../src/trialchimp/proxy/Dockerfile) pins the official
`3.2.31-trixie` image to index
`sha256:8c2b495613c8d6181021046ed1d4601f1b0639706d83fbe3d90d77cac09ddd6a`.
The `linux/amd64` manifest is
`sha256:bee56650fc47aeaac2b06fca04efb31ed5ee76f67e0239f8751a8aa7e773d52c`.
The [vendor bulletin](https://cdn.haproxy.com/blog/december-2026-cve-security-bulletin-2)
lists 3.2.31 as fixed for CVE-2026-158615 and 3.2.30 as fixed for the QUIC issues
covered by that bulletin. HTTP/2 and QUIC remain outside the supported proxy
workflow. This update addresses that bulletin's listed version requirements.
Functional acceptance does not establish the absence of vulnerabilities in
the image or its dependencies. Track residual dependencies in
[Third-party components](../THIRD_PARTY.md).

The updated image passed all 12 Docker E2E tests on Windows x86-64 with
Docker Desktop and Linux Engine 29.10.2. The running proxy reported
`3.2.31-75b34d3`. The tests verified loopback-only publication, runtime
protections, HTTP behavior and session cleanup. No TrialChimp session containers
or networks remained after the run.
