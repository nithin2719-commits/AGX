# Device connectivity proposal (2026-12-16)

## What AGX has
- `tailnet.sh`: `tailscale serve` publishes the loopback dashboard to your tailnet over HTTPS.
- Remote devices sign in once with the dashboard token; the cookie lasts 30 days.
- Remote page and Telegram: follow a session, answer questions, stop it.

**Gap:** the cookie is the same value for every device (derived from the one token). You cannot see which devices are signed in, or remove one without signing out all of them.

## Proposal: keep the transport, add device identity
No TwinDesk or TailRemote code, and no new network listener. Discovery, encryption and reachability stay with Tailscale.

| Phase | Feature | What you see |
|---|---|---|
| D1 | Paired devices | Devices page: name, last seen, address, direct or relayed, latency, permissions, history, Revoke |
| D2 | Send a file or clipboard text | "Send to device" with a confirmation on the sending side and an Accept card on the receiving side |
| D3 | Screen view (optional) | A button that opens a remote-desktop app you installed yourself; AGX only shows whether it is running |

### D1 pairing and permissions
1. On the computer (local session only): **Add device** shows a short code, valid for 2 minutes, single use.
2. The new device enters the code; **both** show a matching number; you confirm on the computer.
3. The device gets its own random credential. Only its hash is stored.
4. Permissions per device, all off except View: `view`, `answer approvals`, `send tasks`, `files`, `clipboard`.
5. Revoke ends that device's requests and open streams at once. Every pairing, use and revoke goes to the audit log.

The dashboard token keeps working for scripts and the `agx` client; an option to turn off token sign-in for browsers comes after D1 is proven.

### Rules (all phases)
- No pairing without a person at the computer. No remote pairing from a remote session.
- A visible indicator while any device is connected.
- Revoke and "Disconnect all" are always reachable.
- **No remote mouse or keyboard from AGX**, no hidden capture, no unlock, no wake of a locked session.

### D3 caution
Do not suggest TailRemote in Tailscale mode on a shared tailnet: any device that can reach it gets the screen and input without approval at the host. TwinDesk pairs per device, but its Hyprland behaviour is not documented. Neither has been run here.

## Rejected
LAN broadcast discovery (Tailscale already lists peers), a second server or port, screen streaming inside AGX, phone calls and SMS, lock and login unlock.
