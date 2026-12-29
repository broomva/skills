---
name: openwa-t3
status: candidate
extends: _meta
threshold: 1
signals:
  prompt_keywords:
    - "/openwa-t3"
    - "install openwa for t3"
    - "openwa and the mcp bridge"
    - "connect whatsapp to t3"
    - "openwa webhook"
    - "openwa thread replies"
    - "conectar whatsapp con t3"
  paths: []
  branch_patterns: []
  linear_labels: []
context_loaders:
  files: []
  entities: []
  skills:
    - "openwa-t3"
default_mode: augment
quality_bar:
  - "Verify the authorized chat, signed wake and actual reply separately."
  - "No live identifiers, credentials, URLs or messages in artifacts."
---

# OpenWA to T3

Connect one authorized WhatsApp conversation to a T3 thread. Separate wake-up
from retrieval, and check the owner direction and duplicate handling before activation.
