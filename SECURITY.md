# Security

## The API key

PokeJev needs one secret: an OpenRouter API key, read from the `OPENROUTER_API_KEY` environment
variable or from a `.env` file (`--env-file` chooses another path).

- `.env` and `*.env` are git-ignored. Never commit a key, and never paste one into an issue.
- The key is sent only to `openrouter.ai`, in the `Authorization` header. It is not written to
  `decisions.jsonl`, `summary.json` or any other run file: the logs keep the model's answer, never the
  request headers.
- Give the harness a dedicated key with a spending limit. `--max-cost` (per game) and
  `--max-total-cost` (per tournament) stop spending inside the harness as well.
- Every release is scanned with gitleaks over the git history and the extracted release assets.

## Reporting a leak or a vulnerability

If you find a key, a secret or personal data in this repository, its history or a release asset, or a
security problem in the code, report it privately through GitHub's private vulnerability reporting
(the repository's Security tab, "Report a vulnerability"). Please do not open a public issue.
