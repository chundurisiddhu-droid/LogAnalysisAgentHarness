import { describe, expect, it } from "vitest";
import { calledAt, styleOf, withDeployment } from "./llmAddress";

const GOOGLE = "https://llm.example/google/v1/endpoints/{deployment}/openapi";

describe("the address of an LLM endpoint", () => {
  it("is completed for each API style", () => {
    const azure = "https://llm.example/openai/deployments/gpt-x/chat/completions";
    expect(calledAt("azure", "https://llm.example/", "2024-10-21", "gpt-x")).toBe(`${azure}?api-version=2024-10-21`);
    expect(calledAt("azure", "https://llm.example", " ", "gpt-x")).toBe(azure);
    expect(calledAt("azure", `${azure}?api-version=1`, "", "gpt-x")).toBe(azure);
    expect(calledAt("openai", "https://llm.example/v1/chat/completions", "", "")).toBe("https://llm.example/v1/chat/completions");
    expect(calledAt("openai", GOOGLE, "", "gemini")).toBe(`${GOOGLE.replace("{deployment}", "gemini")}/chat/completions`);
    expect(calledAt("anthropic", "https://llm.example/claude/v1/", "", "")).toBe("https://llm.example/claude/v1/messages");
    for (const nothing of ["", "https://", "llm.example"]) expect(calledAt("openai", nothing, "", "")).toBe("");
  });

  it("often says which API style it has", () => {
    expect(styleOf(`${GOOGLE}/`)).toBe("openai");
    expect(styleOf("https://llm.example/v1/chat/completions")).toBe("openai");
    expect(styleOf("https://x.example/openai/deployments/gpt-x/chat/completions?api-version=1")).toBe("azure");
    expect(styleOf("https://llm.example/anthropic")).toBe("anthropic");
    for (const either of ["", "https://llm.example", "https://llm.example/v1"]) expect(styleOf(either)).toBeNull();
  });

  it("can stand for all models there", () => {
    expect(withDeployment(GOOGLE.replace("{deployment}", "gemini"), " gemini ")).toBe(GOOGLE);
    for (const other of [GOOGLE, "https://gemini/v1", "https://llm.example/gemini-4/v1"])
      expect(withDeployment(other, "gemini")).toBeNull();
    expect(withDeployment("https://llm.example/gemini/v1", "")).toBeNull();
  });
});
