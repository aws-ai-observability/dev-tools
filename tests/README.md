# Cross-package tests

- `fixtures/<source>/<version>/`: OTLP JSON captured from real libraries with scripted model
  responses. See [fixtures/README.md](fixtures/README.md) for versions, scenarios and how to reproduce.
- `integration/`: tests against real upstream libraries (no AWS calls).
- `compatibility/`: the matrix of supported upstream versions.

Live AWS tests are opt-in only and never run in routine CI.
