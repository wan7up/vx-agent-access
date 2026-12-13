# Desktop Rebuild Reference

This overlays the existing Linux desktop image with a single-user session,
bounded accessibility probes and lifecycle protections. It is not a standalone
upstream image or a migration installer.

Supply a compatible `BASE_IMAGE` to `Dockerfile`. `Dockerfile.server` optionally
embeds your matching `agent-server.release` and this entrypoint, verified using
`SERVER_SHA256`.
That binary is not distributed here. Back up the database first and verify the
binary's schema compatibility; do not downgrade a migrated database in place.

Before using `compose.yaml`, set these private values in a local `.env`:

```dotenv
DESKTOP_IMAGE=your-local-desktop-image:tested
DESKTOP_TOKEN_FILE=/path/to/private/token
DESKTOP_DATA_VOLUME=your-desktop-data-volume
DESKTOP_HOME_VOLUME=your-desktop-home-volume
DESKTOP_NETWORK=your-desktop-network
```

The volumes/network must already exist and match your deployment. The API
defaults to loopback port 6274; the cache upstream example uses that port.
Do not apply this template over a running installation without matching its
paths, volumes, login state and backup plan.

See [compatibility and recovery](../../docs/compatibility-and-recovery.md).

## Process Lifecycle Patch

`agent-server-lifecycle.patch` targets upstream `thisnick/agent-wechat` commit
`533a557a6894fefd6b5235a44221c67a53244c65` (server 0.14.0, V1/V2 migrations).
It is not a patch for arbitrary upstream versions or V3 databases.

The patch replaces UI-driven health checks with process-only recovery, reaps
launched clients, and retries failed launches with 3-30 second backoff. The
failure budget resets only after 60 seconds of continuous process liveness.
Existing unreadable databases are preserved instead of deleted. The entrypoint
keeps Bash as parent to reap the initial desktop children; Docker init must
remain enabled.

Apply the patch to that exact source revision, run its Rust tests, and build
off the production device with the locked dependencies. The patched binary
supports `--check-db`: run it only against a stopped, consistent database copy
with its matching private token before deployment. This check does not start
the desktop or API, but can perform migrations on the copy.

Test text receipt/reply and call audio after deployment. A running container,
healthy HTTP endpoint, or logged-in status alone is not end-to-end acceptance.

## Probe Budget

Both image build paths include `a11y-dump-wrapper.py`. Its execution budget is
12 seconds by default, plus a separate 3-second lock wait, below the server's
30-second command limit. A populated ARM desktop can take 5-6 seconds to scan;
the former 5-second limit could reject a healthy, logged-in client. The timeout
is an upper bound, not a delay added to every request. Explicit environment
overrides remain supported. Keep the lock and timeout even when adjusting the
budget; do not add repeated full desktop scans as a workaround.
