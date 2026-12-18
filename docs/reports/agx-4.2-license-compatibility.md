# License compatibility (2026-12-16)

AGX is MIT (`LICENSE`, Copyright 2026 Nithin G). This is an engineering review, not legal advice.

| Source | License | Copy code into AGX? | Run as a separate program the user installs? | Reimplement the idea? |
|---|---|---|---|---|
| TwinDesk | GPL-3.0 | **No**: would require AGX to be distributed under GPL-3.0 | Yes; do not bundle without review | Yes, from behaviour, not from its code |
| TailRemote | AGPL-3.0 | **No**: same, plus source duty for network use | Yes; do not bundle without review | Yes, same rule |
| sourabhsinha396/opendive | GPL-3.0-only | **No** | Yes | Yes, same rule |
| Astryx | MIT | Yes, with notice | n/a | Yes |
| Sonner, Vaul, skills | MIT | Yes, with notice | n/a | Yes |
| BOT-HARI-01/opendive | MIT | Yes, with notice | Yes | Yes |
| zicojiao/opendive (`KeyMap.swift` adapted from `open-computer-use`, MIT) | MIT | Yes, with both notices | Yes | Yes |

## Rules for implementation
1. No file, function, word list, string table or asset from a GPL/AGPL project enters AGX.
2. The risk-gate source of `sourabhsinha396/opendive` and the device code of TwinDesk and TailRemote were read during this research. Whoever implements the matching AGX feature writes it from the designs in these reports, with AGX's own word lists and names, without those files open.
3. If MIT code is ever copied, add its copyright and permission text to a `THIRD_PARTY_NOTICES.md` in the same change.
4. The proposal in these reports copies **no** external code, so no notice is needed today.

## New dependencies proposed
| Dependency | Use | License | Status |
|---|---|---|---|
| `wlrctl` (optional, system package) | pointer click on wlroots compositors | believed MIT | **verify before adopting**; not installed here |

Nothing else is added.
