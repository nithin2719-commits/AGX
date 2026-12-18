# Prioritized roadmap (2026-12-16)

Size is relative (S, M, L), not a time estimate. Each stage stops for your approval.

| Order | Item | Size | Why here | Gate to start |
|---|---|---|---|---|
| **1** | F1 truthful desktop approvals + locked-screen refusal | S | existing safety gap; F4 depends on it | your approval |
| **1** | Modal focus trap and return | S | existing accessibility gap | your approval |
| **2** | Notifications, in-app confirm/prompt | M | used everywhere | stage 1 done |
| **3** | D1 paired devices and revocation | M | existing remote access becomes controllable | permission matrix agreed |
| **4** | Spike: can a local vision model find controls? | S | decides whether F4 is worth building | a written pass mark, for example 8 of 10 targets on 20 real screens, chosen before measuring |
| **5** | F4 supervised desktop loop (+F5 companion) | L | the distinctive feature | spike passed; you accept `wlrctl` and cloud-vision policy |
| **6** | Light theme | L | polish; touches most CSS | you want it |
| **7** | D2 file and clipboard send; D3 viewer launcher | M | convenience | D1 proven |

## Not on the roadmap
Embedding any reviewed repository; React rewrite; Vaul; screen streaming; remote input or unlock; a second voice pipeline.

## Still open from 4.1 (do not lose)
Real-voice speech test, Windows verification, startup hitches and NVIDIA frame rate, production still on 3.1.1.

## Decisions for you
1. Approve stage 1?
2. Should screenshots ever go to a cloud vision model, or local only?
3. Is a light theme wanted at all?
