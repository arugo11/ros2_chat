import { describe, expect, it } from "vitest";
import {
  normalizeSendTarget,
  TARGET_CHANNEL,
  TARGET_DM_USER,
  TARGET_THREAD
} from "./targets.js";

describe("normalizeSendTarget", () => {
  it("normalizes a raw Discord channel id using the guild id", () => {
    const target = normalizeSendTarget(
      {
        target: {
          adapter_name: "discord",
          target_id: "12345",
          target_type: TARGET_CHANNEL
        },
        text: "hello"
      },
      "999"
    );
    expect(target.targetId).toBe("discord:999:12345");
    expect(target.type).toBe("channel");
  });

  it("requires adapter_name for DM targets", () => {
    expect(() =>
      normalizeSendTarget({
        target: {
          adapter_name: "",
          target_id: "u1",
          target_type: TARGET_DM_USER
        },
        text: "hello"
      })
    ).toThrow(/adapter_name/);
  });

  it("requires normalized ids for thread targets", () => {
    expect(() =>
      normalizeSendTarget({
        target: {
          adapter_name: "discord",
          target_id: "12345",
          target_type: TARGET_THREAD
        },
        text: "hello"
      })
    ).toThrow(/normalized thread ID/);
  });
});
