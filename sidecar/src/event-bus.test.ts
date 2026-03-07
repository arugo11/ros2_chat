import { describe, expect, it } from "vitest";
import { SidecarEventBus } from "./event-bus.js";

describe("SidecarEventBus", () => {
  it("replays recent events and drops old ones when buffer is full", () => {
    const bus = new SidecarEventBus(2);
    bus.publish({
      adapter_name: "discord",
      attachments: [],
      channel_id: "c1",
      is_dm: false,
      is_mention: false,
      message_id: "m1",
      text: "one",
      thread_id: "t1",
      type: "message",
      user_id: "u1",
      user_name: "alice"
    });
    bus.publish({
      adapter_name: "discord",
      attachments: [],
      channel_id: "c1",
      is_dm: false,
      is_mention: false,
      message_id: "m2",
      text: "two",
      thread_id: "t1",
      type: "message",
      user_id: "u1",
      user_name: "alice"
    });
    bus.publish({
      adapter_name: "discord",
      attachments: [],
      channel_id: "c1",
      is_dm: false,
      is_mention: false,
      message_id: "m3",
      text: "three",
      thread_id: "t1",
      type: "message",
      user_id: "u1",
      user_name: "alice"
    });

    const replay = bus.replaySince(1);
    expect(replay).toHaveLength(2);
    expect(replay[0].event.text).toBe("two");
    expect(replay[1].event.text).toBe("three");
  });
});
