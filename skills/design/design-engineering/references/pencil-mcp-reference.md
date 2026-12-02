# Pencil canvas workflow

Confirm Pencil is connected and check the tools exposed by your client.
The [installation guide](https://docs.pencil.dev/getting-started/installation)
covers supported setups. The [MCP guide](https://docs.pencil.dev/getting-started/ai-integration)
describes the current tool surface.

1. Inspect the active document and the target page or nodes before editing.
   Current Pencil exposes this through `get_app_state` and `execute`.
2. Load the editor's schema and operation guide when needed. In current
   Pencil, `read_skill` can provide `pen-schema.md` and `execute.md`. Use the
   live schemas if another connector exposes different tool names.
3. Reuse existing styles and components. Give layers useful names and build
   with representative content. Check layout constraints at the target widths.
4. Capture the changed frame. Current Pencil uses the `TakeScreenshot`
   operation through `execute`. Inspect the result, including clipping and
   hierarchy, before calling it ready.
5. Confirm the correct document before saving. Use the connector's available
   save or export operation. Treat a canvas screenshot as design evidence and
   exercise behavior in the implemented interface.

For headless operation and exports, use the
[official CLI reference](https://docs.pencil.dev/for-developers/pen-cli).
