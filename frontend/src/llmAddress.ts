// The address of an LLM endpoint: what LUMINA makes of it, as harness/llm.py and
// services/llm_endpoints.py do on the server.
import type { ApiStyle } from "./api";

/** Stands in an address for the name of the deployment. */
export const DEPLOYMENT = "{deployment}";

const AZURE = "/openai/deployments/";

/** Where a model is called; empty as long as there is no address. */
export function calledAt(style: ApiStyle, address: string, version: string, deployment: string): string {
  const name = deployment.trim() || DEPLOYMENT;
  let base = address.trim().replace(/\/+$/, "");
  if (style === "azure") base = base.split(AZURE)[0];
  if (style === "openai") base = base.replace(/\/chat\/completions$/, "");
  if (style === "anthropic") base = base.replace(/\/v1\/messages$/, "").replace(/\/v1$/, "");
  base = base.replace(/\/+$/, "").replaceAll(DEPLOYMENT, name);
  if (!/^https?:\/\/[^/]/.test(base)) return "";
  if (style === "anthropic") return `${base}/v1/messages`;
  if (style === "openai") return `${base}/chat/completions`;
  return `${base}${AZURE}${name}/chat/completions${version.trim() && `?api-version=${version.trim()}`}`;
}

/** The API style that an address most likely has; null if it doesn't say. */
export function styleOf(address: string): ApiStyle | null {
  const path = address.trim().split(/[?#]/)[0].replace(/\/+$/, "");
  if (path.includes(AZURE)) return "azure";
  if (/\/(v1\/messages|anthropic)$/.test(path)) return "anthropic";
  if (/\/(chat\/completions|openapi|openai|openai\/v1)$/.test(path)) return "openai";
  return null;
}

/** The address with {deployment} where it has the deployment's name now; null if it hasn't. */
export function withDeployment(address: string, deployment: string): string | null {
  const name = deployment.trim();
  const parts = address.trim().split("/");
  // Not in Azure's own part of the address: LUMINA writes that itself.
  if (!name || address.includes(AZURE) || !parts.slice(3).includes(name)) return null;
  return parts.map((part, i) => (i > 2 && part === name ? DEPLOYMENT : part)).join("/");
}
