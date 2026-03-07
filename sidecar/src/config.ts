import { config as loadDotenv } from "dotenv";
import path from "node:path";

export interface SidecarConfig {
  botUsername: string;
  discordGuildId?: string;
  enabledAdapters: string[];
  envFile?: string;
  gatewayDurationMs: number;
  host: string;
  port: number;
  redisUrl?: string;
}

const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = 8085;
const DEFAULT_GATEWAY_DURATION_SEC = 540;
const DEFAULT_BOT_USERNAME = "ros2-chat-bot";

export function loadConfig(): SidecarConfig {
  const envFile =
    process.env.ROS2_CHAT_ENV_FILE ||
    process.env.DOTENV_CONFIG_PATH ||
    path.resolve(process.cwd(), ".env");
  loadDotenv({ path: envFile, override: false });

  const enabledAdapters = (
    process.env.ROS2_CHAT_ENABLED_ADAPTERS || "discord"
  )
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);

  return {
    botUsername: process.env.ROS2_CHAT_BOT_USERNAME || DEFAULT_BOT_USERNAME,
    discordGuildId: process.env.DISCORD_GUILD_ID || undefined,
    enabledAdapters,
    envFile,
    gatewayDurationMs:
      parseInteger(
        process.env.ROS2_CHAT_GATEWAY_DURATION_SEC,
        DEFAULT_GATEWAY_DURATION_SEC
      ) * 1000,
    host: process.env.ROS2_CHAT_HTTP_HOST || DEFAULT_HOST,
    port: parseInteger(process.env.ROS2_CHAT_HTTP_PORT, DEFAULT_PORT),
    redisUrl: process.env.REDIS_URL || undefined
  };
}

function parseInteger(value: string | undefined, defaultValue: number): number {
  if (!value) {
    return defaultValue;
  }
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) ? parsed : defaultValue;
}
