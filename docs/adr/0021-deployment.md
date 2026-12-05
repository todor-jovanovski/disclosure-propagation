# The system runs on in-house hardware or the author's Mac, on a private network

The pipeline, the serving database and the API run under a process manager on the in-house GPU machine when it is available, otherwise on the author's Mac, because the single-machine engines fit the data scale and nothing needs to be rented.
Raw data and the serving database are backed up to storage the author controls.
The API is reachable only over a Tailscale private network with a device token, which also enforces the single-user deployment of [ADR-0018](0018-personal-deployment.md); push notifications travel through Expo's service and carry only the Event and its Expected impact.

## Considered Options

- A rented dedicated server, rented GPUs and object storage without egress fees: paid, and unnecessary with in-house hardware.

## Consequences

Development runs on a sampled dataset on the author's Mac with the same code and configuration.
The app is installed as local builds on iOS and Android; store listings are optional.
CI runs on GitHub Actions once the author creates a private remote; until then the repository stays local.
