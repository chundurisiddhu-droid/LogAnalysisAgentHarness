// How an AI assistant is connected to LUMINA's MCP server: the MCP guide shows it with a placeholder
// for the key, LUMINA Admin with the key it just made.

export const YOUR_KEY = "lmn_YOUR_KEY";

/** The address MCP clients connect to: this server's /mcp. */
export function mcpUrl() {
  return `${window.location.origin}/mcp`;
}

/** Without `--scope user`, Claude Code knows LUMINA only in the folder where this ran. */
export function claudeCodeCommand(key: string) {
  return `claude mcp add --transport http lumina ${mcpUrl()} --scope user --header "Authorization: Bearer ${key}"`;
}

/** VS Code asks for the key when it first connects, so the key is not in the file. */
export function vsCodeConfig() {
  return JSON.stringify(
    {
      inputs: [{ type: "promptString", id: "lumina-key", description: "LUMINA MCP key", password: true }],
      servers: {
        lumina: { type: "http", url: mcpUrl(), headers: { Authorization: "Bearer ${input:lumina-key}" } },
      },
    },
    null,
    2,
  );
}

/** The shape most other assistants read. */
export function otherConfig(key: string) {
  return JSON.stringify(
    { mcpServers: { lumina: { type: "http", url: mcpUrl(), headers: { Authorization: `Bearer ${key}` } } } },
    null,
    2,
  );
}
