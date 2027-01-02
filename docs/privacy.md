# Privacy and data handling

[Home](../README.md) · [Português (Brasil)](privacy.pt-BR.md) · [Reports](reports.md)

## Requests and terminal output

- `check` requests the supplied URL. `scan` fetches the OpenAPI document and lists operations without executing them. Test requests go to the selected API and can include configured paths, parameters, permitted headers and, for controlled Docker POST, a synthetic JSON body. The receiving service may record that data.
- The direct HTTP client verifies TLS, ignores environment proxy settings and does not follow redirects. URLs with embedded credentials are rejected. Diagnostic messages omit raw target URLs and payloads. Discovery still displays route templates, parameter names and available descriptions. Redaction of descriptions is limited to recognized patterns. Suite previews and results can display authored IDs, route templates or verification metadata. Use synthetic names and inputs and keep secrets out of commands, contracts and suites. Shell history and captured terminal output are managed outside TrialChimp.
- OpenAPI suggestions use the chosen local JSON file. Contract compilation does not fetch external references. The Docker build can download images and wheels and uses Docker's existing credential configuration. The isolated demonstration runs separately from the build.

## Files and retention

API authentication for direct HTTPS checks and tests uses a hidden prompt.
TrialChimp keeps the credential in process memory for the current invocation.
It does not persist the credential or pass it to the demo or to discovery.
Only the selected HTTPS origin receives the authentication header. The value
and header are excluded from the result model and reports.

- Reports are created locally on request as JSON, HTML, CSV or PDF. HTML and PDF can be viewed offline, and the renderers do not fetch external resources. Reports use case positions and omit authored IDs, raw URLs, query values, headers and bodies. They can still contain timestamps, statuses, diagnostics, software version and the OpenAPI file fingerprint. Review any artifact before sharing it.
- Reports require a new path on a local filesystem that supports hard links. The exporter stages the complete file before publishing it. Files are not overwritten. Suite templates and exported suggestions are separate local files. Customized suites can contain the inputs and expectations you enter.
- There is no persistent run history or automatic retention policy for reports and suites. TrialChimp processes run results for the current invocation. Files you save remain under your control. The demo's registration state is held in its process memory for one session. An abrupt host or Engine shutdown can leave Docker resources, and the built images are retained. See [Docker cleanup and limitations](docker-and-validation.md#docker-demonstration).
