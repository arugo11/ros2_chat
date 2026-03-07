import type { Message, Thread } from "chat";
import type { SidecarAttachment, SidecarMessageEvent } from "./event-bus.js";

export function normalizeIncomingMessage(
  adapterName: string,
  thread: Thread,
  message: Message
): SidecarMessageEvent {
  const normalizedChannelId =
    thread.adapter.channelIdFromThreadId?.(message.threadId || thread.id) ||
    thread.channelId;
  return {
    adapter_name: adapterName,
    attachments: message.attachments.map(normalizeAttachment),
    channel_id: normalizedChannelId,
    is_dm: thread.isDM,
    is_mention: Boolean(message.isMention),
    message_id: message.id,
    text: message.text,
    thread_id: message.threadId || thread.id,
    type: "message",
    user_id: message.author.userId,
    user_name: message.author.fullName || message.author.userName
  };
}

function normalizeAttachment(attachment: Message["attachments"][number]): SidecarAttachment {
  return {
    content_type: attachment.mimeType || "",
    filename: attachment.name || "",
    size_bytes: attachment.size || 0,
    url: attachment.url || ""
  };
}

export function shouldIgnoreIncomingMessage(message: Message): boolean {
  return message.author.isBot === true || message.author.isMe === true;
}
