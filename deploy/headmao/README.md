# Standalone Linux desktop text worker

See [v2 setup and migration](../../docs/basic-deployment.md) and
[the placeholder configuration](config.example.json). `headmao` is the service name.

An alternative to the OpenClaw text path, not a second writer. Requires the
existing 0.x official Linux desktop environment and a dedicated account. This
does not use the native protocol client. Desktop automation can still violate
service terms. Keep deployment credentials, display names and chat IDs private.

- System service: headmao.service. Python 3.11+ standard library on the host;
  the desktop helper runs with the existing container's AT-SPI, xclip and xdotool.
- Keep /etc/headmao/config.json private (0600). Explicitly transfer only the
  settings needed by this deployment. Private group context is opt-in via
  friends_chat; no legacy plugin, archive or tool is imported automatically.
- Install services/headmao.py and services/headmao_desktop.py under /opt/headmao
  with scripts/wechat-group-call.py installed as executable wechat-group-call.
  The service sets HEADMAO_CONFIG for the helper; both use the authenticated
  desktop directly on loopback port 6274. Leave incoming Xiaozhi running.
  Retire the 6175 proxy only after checking for other consumers and a dry run.
  No OpenClaw binary or workspace is used at runtime.
- Run python3 -I /opt/headmao/headmao.py --check for desktop, chat and synthetic
  model checks. This consumes a model request but never sends a chat message.
  Disable competing VX senders before enabling the system service. Do not
  stop a shared Gateway if other channels still need it.
- The first poll seeds one cursor per chat. Per-chat local IDs must be monotonic.
  No backlog replay on first use. Direct messages and mentions are claimed
  in order. Two model workers share a single desktop writer. A temporary model
  error gets one retry. Text waits through calls; the catch-up window starts
  five minutes before service start, with 40 to 500 recent rows per read.
  Older gaps are logged, not replayed. Calls require an explicit current
  mention, an unambiguous member and a command since startup under 90 seconds
  old. Common deferrals are rejected, not scheduled. The member picker must
  have only one matching checkbox across names and aliases, before and after
  selection. Up to 24 recent entries are used for context. Media and explicit search
  requests have separate short timeouts. No old agent tool or shell commands.
- Cursor commits precede side effects. A durable generation marker lets the
  worker re-read an unchanged DM or mention within five minutes of claim,
  provided there is no newer self message. No recovery of proactive, note
  command or dial jobs. Clear the marker before attempting desktop delivery.
  Ambiguous sends and refused windows require a new user message.
  Independent reply digests are checked for 120 seconds without blocking
  the next request. Each echo can confirm only one send. Confirmed means a new
  matching self message in the intended conversation,
  not recipient read confirmation. Each chat uses a unique pinned name and ID.
  A renamed chat, duplicate title, unexpected focus or non-empty draft must
  fail closed. Do not use the UI interactively during automation.
- Explicit remember/forget commands store short notes locally, scoped by
  conversation and sender. No count-based eviction. At most 12 for the
  current author enter a direct reply, ranked by shared adjacent character
  pairs with recent entries first on ties. Forget requires the same fact text
  and removes only the note, not desktop history. Notes and chat context can
  reach the configured model endpoint. Use HTTPS and avoid secrets.
- Check journalctl -u headmao and /var/lib/headmao/state.sqlite for results.
  Verify real private and group replies with distinct non-sensitive messages,
  incoming and outgoing calls, restart behavior and multi-day resource usage
  before removing any legacy files. Stop this service before re-enabling a
  previous sender. Do not roll back automatically on a send error.

The separate [skip-appex.patch](../desktop-rebuild/skip-appex.patch) applies to a11y-dump.real from the pinned
desktop image. Verify its source hash and patch with zero fuzz; install as
executable a11y-chat-only next to the desktop Compose file. desktop-mount.patch
adds a read-only bind for future recreation. It does not modify a running
container. No changes to the 12s budget, official client, voice or network.
