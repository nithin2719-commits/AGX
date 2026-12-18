# Security assessment (2026-12-16)

## A. Found in AGX during this review (existing code, not fixed)

### A1. Desktop approvals do not show what will happen: high
Reproduced with an approver that records its input and refuses (nothing was typed):

| Call | What the approver received |
|---|---|
| `type_text` "rm -rf ~/x; hello boss I quit" | `{'action': 'type_text'}` |
| `clipboard_set` "secret" | `{'action': 'clipboard_set'}` |
| `cursor_move` 5,6 | `{'action': 'cursor_move'}` |
| `press_key` Return | `{'action': 'press_key Return'}` |

`agent.computer` builds the approval payload from the action name (plus the app or key for `launch` and `press_key`). The web card's detail line therefore reads `type_text`; the terminal asks "Go ahead?". You approve text you have not seen, typed into a window that is not named.
**Fix:** pass text, coordinates and the target window to the approver (secrets redacted); re-check the window before typing; policy matching keeps using the action name.

### A2. No check for a locked screen before desktop input: low
No lock check was found in `agent.computer`. Input sent while locked goes to the lock screen. Refuse input while locked.

### A3. One shared sign-in for all remote devices: medium
No per-device identity or revocation. See the device proposal.

### A4. Hard-coded database password: low
`dashboard.py` (near line 284) holds the local Neo4j password in source, and the repository is on GitHub. The address defaults to loopback. Move it to configuration and change it.

## B. External projects, if anyone runs them beside AGX
| Project | Risk |
|---|---|
| TailRemote | Tailscale mode: no pairing, no host approval; tailnet membership gives screen and input. Direct mode: token over plain HTTP, in the URL. Optional privileged unlock helper. |
| TailRemote | README asks agents to fetch and follow remote install instructions. Do not let AGX act on such text. |
| TwinDesk | Tokens in plain files; wide Windows firewall rules; very large attack surface (phone, camera, calls, KVM). |
| OpenDive (all) | Screen content goes to the chosen model; screen text can inject instructions; risk detection is word based. |
| All nine | Young projects or fast releases; pin versions and check signatures before installing anything. |

## C. Risks of the proposed features
| Risk | Control |
|---|---|
| Screen text steers the agent | treat frames as untrusted; approval decided by target, outside the model |
| Screenshot leaks private data | local vision model by default; cloud only after an explicit choice; frames not kept unless asked; show when a frame is sent |
| Wrong click | window and target re-checked; one approval per risky step; Stop and mouse movement halt the loop |
| Unattended use | the loop is refused in routines, crews, bots and remote sessions until separately approved |
| Stolen device credential | per device, hashed at rest, least permission, revocable, audited |
| Pairing guessing | short-lived single-use code, rate limit, confirmation at the computer |

## D. Invariants
One permission system (`security.py`), one audit log, one microphone owner, no new listener, sandbox not weakened for tests, no hidden access.
