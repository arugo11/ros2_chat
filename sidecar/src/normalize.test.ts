import { describe, expect, it } from "vitest";
import {
  normalizeIncomingMessage,
  shouldIgnoreIncomingMessage
} from "./normalize.js";

describe("normalizeIncomingMessage", () => {
  it("maps thread and message fields into ROS-friendly JSON", () => {
    const thread = {
      adapter: { name: "discord" },
      channelId: "discord:guild:channel",
      id: "discord:guild:channel:thread",
      isDM: false
    };
    const message = {
      attachments: [
        {
          mimeType: "image/png",
          name: "image.png",
          size: 123,
          url: "https://example.com/image.png"
        }
      ],
      author: {
        fullName: "Alice Doe",
        isBot: false,
        isMe: false,
        userId: "u1",
        userName: "alice"
      },
      id: "m1",
      isMention: true,
      text: "hello",
      threadId: "discord:guild:channel:thread"
    };

    const event = normalizeIncomingMessage(
      "discord",
      thread as never,
      message as never
    );

    expect(event.adapter_name).toBe("discord");
    expect(event.user_name).toBe("Alice Doe");
    expect(event.attachments[0]?.filename).toBe("image.png");
    expect(event.is_mention).toBe(true);
  });

  it("ignores bot-authored messages", () => {
    expect(
      shouldIgnoreIncomingMessage({
        author: { isBot: true, isMe: false }
      } as never)
    ).toBe(true);
    expect(
      shouldIgnoreIncomingMessage({
        author: { isBot: false, isMe: true }
      } as never)
    ).toBe(true);
  });
});
