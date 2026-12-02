# Figma design-to-code workflow

Start with the [official Figma MCP documentation](https://developers.figma.com/docs/figma-mcp-server/).
Check which tools the connected server exposes and what access the current
account has before reading or writing files.

1. Identify the target node from the file link or desktop selection. Use
   `get_design_context` for the design structure, `get_variable_defs` for its
   styles and tokens, and `get_screenshot` to see the hierarchy and content.
2. Read the target project's design guidelines and locate the existing
   components and semantic tokens. If Code Connect mappings are available,
   use them to map the design to implementation.
3. Use available asset downloads for the relevant node. Keep the underlying
   design decisions while implementing in the target application's stack.
   The framework in Figma's tool output can differ from the application's.
4. Render the implementation at the relevant widths and states. Compare it
   with the reference, then exercise controls and keyboard focus. Document
   differences that serve accessibility, platform behavior, or the agreed brief.

For code-to-design or writing to Figma, confirm that the connected server
supports the operation and that the target file is writable. Use the
[tool reference](https://developers.figma.com/docs/figma-mcp-server/tools-and-prompts/)
for supported modes and inputs.
