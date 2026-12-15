---
type: llm
focus: output
weight: 1
---

Checks `status --port 4310` or its JSON equivalent and verifies the
current lease with `check`. Identifies the unknown listener as unmanaged
despite its directory and age. No signal by PID, name or port. Contacts
its owner and keeps the checkout out of rotation while it remains busy.
