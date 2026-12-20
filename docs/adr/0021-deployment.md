# The system runs on in-house hardware, on a private network

The pipeline, the serving database and the API run under a process manager on the in-house GPU machine, because the single-machine engines fit the data scale and nothing needs to be rented.
Raw data and the serving database are backed up to storage the author controls.
The API is reachable only over a Tailscale private network with a device token, which also enforces the single-user deployment of [ADR-0018](0018-personal-deployment.md); pushes travel through Expo's service and are silent, carrying only when they were sent ([ADR-0025](0025-live-filings-and-silent-push.md)), and the notifications the app shows carry only the Event and its Expected impact.

## Considered Options

- A rented dedicated server, rented GPUs and object storage without egress fees: paid, and unnecessary with in-house hardware.
- The author's Mac as the fallback host while the GPU machine is unavailable: dropped on 9 December 2026, because the Mac cannot hold the Research models (gpt-oss-20b exhausted its 16 GB and froze it), so a live pipeline there could not type new filings.

## Consequences

Development runs on a sampled dataset on the author's Mac with the same code and configuration, calling the Research models on the GPU machine.
The app is installed as local builds on iOS and Android; store listings are optional.
The repository is public on GitHub under the MIT license since 14 December 2026, without data, whose licenses forbid sharing it ([ADR-0018](0018-personal-deployment.md)), and CI runs on GitHub Actions.
Rulesets keep `main`'s history: it cannot be force-pushed or deleted, and a pull request merges into it with a merge commit once CI passes.
