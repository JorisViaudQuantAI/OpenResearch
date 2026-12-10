# Kaggle backend feasibility probe

Fork-only experiment for [issue #551](https://github.com/alphaXiv/OpenResearch/issues/551). This is not an implemented orx backend. It verifies the public API boundary before choosing a product architecture.

The probe creates a unique private CPU kernel with Internet access disabled, containing only a tiny synthetic linear regression. It checks the slope, intercept and MSE, and associates a random run ID with its logs and artifact. No research repository, dataset or secret is uploaded. The explicit submit action attempts only one launch and records the returned version; it refuses automatic resubmission even if the outcome is uncertain. Collection uses that exact version.

## Run locally

Use Python 3.11+ and your own authenticated Kaggle CLI environment. The released client is pinned to 2.2.5. Do not copy tokens into this repository or into chat.

```sh
python -m venv .venv-kaggle
. .venv-kaggle/bin/activate
python -m pip install kaggle==2.2.5
python scripts/kaggle-probe/probe.py prepare --owner YOUR_KAGGLE_USERNAME --directory /tmp/orx-kaggle-probe
```

Preparation is entirely offline. Inspect the generated source and metadata. The next command explicitly uploads and launches one private CPU notebook under the named account (uses its quota). Use a new directory for each experiment.

```sh
python scripts/kaggle-probe/probe.py submit --directory /tmp/orx-kaggle-probe
python scripts/kaggle-probe/probe.py collect --directory /tmp/orx-kaggle-probe
```

The expected result is slope 3, intercept -2 and MSE 0. The output must match the specific run ID in both the artifact and log. If collection stops, run collect again. If submission was interrupted before the version was recorded, inspect the notebook on Kaggle and supply its confirmed version with collect --recover-version N; never submit blindly again. The probe does not stop or delete remote notebooks. A local polling timeout is not remote cancellation; stop a running notebook from the Kaggle interface if needed.

## Product design to validate

- Reuse SourceSnapshot, the fenced run engine, and the shared API adapter as used by Hugging Face Jobs. Each run needs a deterministic, private remote identity and its confirmed notebook version; retry recovery must not produce a second run.
- Verify small embedded source archives versus a versioned private dataset for larger snapshots, including size limits, artifact retention, and dataset permissions. Never include credentials in a source archive.
- Validate live log retrieval/resumption and metrics, CPU then GPU, queue and rate-limit handling, and a real research experiment. Status polling and output retrieval are version-scoped in the current released client.
- Cancellation is a release blocker: the supported API needs a session ID and the public slug-to-session contract is unresolved. Do not infer the ID from the version, use undocumented editor endpoints or delete the kernel as cancellation. See [Kaggle CLI #1169](https://github.com/Kaggle/kaggle-cli/issues/1169).
- Agree on authentication, quota presentation and the desktop setup flow before adding a managed dependency and a public backend kind. Follow OpenResearch's compatibility, egress, and end-to-end testing rules.

## Evidence

Offline checks: packaging and execution of the synthetic script, artifact/log reconciliation, rejection of a mismatched run ID, refusal of a duplicate submission, and Python compilation. No authenticated Kaggle calls, cancellation, GPU runs, or application integration have been tested. The probe is deliberately isolated from product code.

References: [Kaggle kernel commands](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md), [kernel metadata](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels_metadata.md), [released package](https://pypi.org/project/kaggle/2.2.5/), [version-scoped retrieval fix](https://github.com/Kaggle/kaggle-cli/issues/1200).
