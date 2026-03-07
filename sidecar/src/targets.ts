export interface SendMessageTarget {
  adapter_name: string;
  target_id: string;
  target_type: number;
}

export interface SendMessagePayload {
  target: SendMessageTarget;
  text: string;
}

export interface NormalizedSendTarget {
  adapterName: string;
  targetId: string;
  type: "channel" | "dm_user" | "thread";
}

export const TARGET_THREAD = 0;
export const TARGET_CHANNEL = 1;
export const TARGET_DM_USER = 2;

export function normalizeSendTarget(
  payload: SendMessagePayload,
  defaultDiscordGuildId?: string
): NormalizedSendTarget {
  const adapterName = payload.target.adapter_name.trim();
  const targetId = payload.target.target_id.trim();

  if (!payload.text.trim()) {
    throw new Error("text must be a non-empty string");
  }
  if (!targetId) {
    throw new Error("target.target_id must be a non-empty string");
  }

  switch (payload.target.target_type) {
    case TARGET_THREAD:
      if (!targetId.includes(":")) {
        throw new Error("Thread target_id must be a normalized thread ID");
      }
      return {
        adapterName: adapterName || targetId.split(":")[0] || "discord",
        targetId,
        type: "thread"
      };

    case TARGET_CHANNEL:
      if (targetId.includes(":")) {
        return {
          adapterName: adapterName || targetId.split(":")[0] || "discord",
          targetId,
          type: "channel"
        };
      }
      if (adapterName === "discord" && defaultDiscordGuildId) {
        return {
          adapterName,
          targetId: `discord:${defaultDiscordGuildId}:${targetId}`,
          type: "channel"
        };
      }
      throw new Error(
        "Channel target_id must be normalized, or adapter_name=discord with DISCORD_GUILD_ID set"
      );

    case TARGET_DM_USER:
      if (!adapterName) {
        throw new Error("DM_USER targets require adapter_name");
      }
      return {
        adapterName,
        targetId,
        type: "dm_user"
      };

    default:
      throw new Error(`Unsupported target_type: ${payload.target.target_type}`);
  }
}
