# deploy/ — committed manifests from the live-validated deployment

These manifests are the sanitized form of the deployment that was live-validated
on the OpenShift lab cluster. They contain no image digests, no secret values,
and no hardcoded lab namespace.

## Prerequisites

- Build the image from this repo (`docker build -t agent-authority .`) and push
  it to a registry your cluster can pull from.
- **Pin by digest for any real deployment** — the digest used in live validation
  is recorded in `docs/evidence/2026-12-19-live-lifecycle.md`
  (`sha256:339235cb…`).

## Env / secret contract (from the main README)

| Env var | Meaning |
|---|---|
| `AUTHORITY_LISTEN` | listen address, default `0.0.0.0:8080` |
| `AUTHORITY_CONFIG` | path to the tier policy YAML |
| `AUTHORITY_JOURNAL` | append the decision journal to this file (empty = memory only) |

## Apply

```sh
oc apply -k deploy/ -n <your-namespace>
# or, to have kustomize set the namespace:
# uncomment `namespace:` in kustomization.yaml, then:
# oc apply -k deploy/
```

## Live-validation evidence

See `docs/evidence/2026-12-19-live-lifecycle.md` for the full validation
record, including the image digest used.
