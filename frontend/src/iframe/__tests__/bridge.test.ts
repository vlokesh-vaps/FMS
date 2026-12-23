import { describe, expect, it } from "vitest";
import { isTrustedOrigin, validateParentMessage } from "../bridge";

describe("Iframe postMessage security", () => {
  const allowed = ["https://fms.vapstech.com", "https://*.vapstech.com", "http://localhost:8765"];

  it("accepts exact and wildcard subdomain origins", () => {
    expect(isTrustedOrigin("https://fms.vapstech.com", allowed)).toBe(true);
    expect(isTrustedOrigin("https://portal.vapstech.com", allowed)).toBe(true);
    expect(isTrustedOrigin("http://localhost:8765", allowed)).toBe(true);
  });

  it("rejects untrusted or null origins", () => {
    expect(isTrustedOrigin("https://evil.example.com", allowed)).toBe(false);
    expect(isTrustedOrigin("null", allowed)).toBe(false);
    expect(isTrustedOrigin("", allowed)).toBe(false);
  });

  it("validates message structure and allowed types", () => {
    const validEvent = {
      origin: "https://fms.vapstech.com",
      data: { type: "INIT_APPLICATION", payload: { theme: "dark" } },
    } as MessageEvent;
    expect(validateParentMessage(validEvent, allowed)?.type).toBe("INIT_APPLICATION");

    const invalidType = {
      origin: "https://fms.vapstech.com",
      data: { type: "UNKNOWN_ACTION", payload: {} },
    } as MessageEvent;
    expect(validateParentMessage(invalidType, allowed)).toBeNull();

    const untrustedOrigin = {
      origin: "https://attacker.com",
      data: { type: "RESET_APPLICATION" },
    } as MessageEvent;
    expect(validateParentMessage(untrustedOrigin, allowed)).toBeNull();
  });
});
