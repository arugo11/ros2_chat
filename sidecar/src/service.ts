import { createDiscordAdapter, type DiscordAdapter } from "@chat-adapter/discord";
import { createMemoryState } from "@chat-adapter/state-memory";
import { createRedisState } from "@chat-adapter/state-redis";
import { Chat, ConsoleLogger, type Adapter, type Logger } from "chat";
import type { StateAdapter } from "chat";
import type { SidecarConfig } from "./config.js";
import { SidecarEventBus, type SidecarEventEnvelope } from "./event-bus.js";
import { GatewaySupervisor } from "./gateway-supervisor.js";
import {
  normalizeIncomingMessage,
  shouldIgnoreIncomingMessage
} from "./normalize.js";
import {
  normalizeSendTarget,
  type SendMessagePayload
} from "./targets.js";

type BridgeAdapterMap = {
  discord?: DiscordAdapter;
};

type ConnectableStateAdapter = StateAdapter & {
  connect?: () => Promise<void>;
  disconnect?: () => Promise<void>;
};

export interface SendMessageResult {
  adapter_name: string;
  channel_id: string;
  error_message: string;
  message_id: string;
  success: boolean;
  thread_id: string;
}

export interface CreateThreadPayload {
  initial_text: string;
  parent_target: SendMessagePayload["target"];
  subscribe: boolean;
  thread_title: string;
}

export interface CreateThreadResult {
  adapter_name: string;
  channel_id: string;
  error_message: string;
  message_id: string;
  success: boolean;
  thread_id: string;
}

export class ChatBridgeService {
  private readonly eventBus = new SidecarEventBus(500);
  private readonly logger: Logger;
  private chat: Chat<BridgeAdapterMap> | null = null;
  private gatewaySupervisor: GatewaySupervisor | null = null;
  private message = "starting";
  private started = false;
  private stateAdapter: ConnectableStateAdapter | null = null;
  private stateBackend = "memory";

  constructor(private readonly config: SidecarConfig) {
    this.logger = new ConsoleLogger("info").child("ros2-chat-sidecar");
  }

  async start(): Promise<void> {
    if (this.started) {
      return;
    }

    this.stateAdapter = await this.createStateAdapter();
    const adapters = this.createAdapters();

    this.chat = new Chat<BridgeAdapterMap>({
      userName: this.config.botUsername,
      adapters,
      state: this.stateAdapter,
      logger: "info"
    });
    this.registerHandlers();
    await this.chat.initialize();

    const discord = adapters.discord;
    if (discord) {
      this.gatewaySupervisor = new GatewaySupervisor(
        discord,
        this.config.gatewayDurationMs,
        this.logger.child("gateway")
      );
      this.gatewaySupervisor.start();
    }

    this.started = true;
    this.message = "ready";
  }

  async stop(): Promise<void> {
    if (this.gatewaySupervisor) {
      await this.gatewaySupervisor.stop();
      this.gatewaySupervisor = null;
    }
    if (this.stateAdapter?.disconnect) {
      await this.stateAdapter.disconnect();
    }
    this.started = false;
    this.message = "stopped";
  }

  health(): Record<string, unknown> {
    const gateway = this.gatewaySupervisor?.snapshot() || {
      connected: false,
      message: "Gateway not configured"
    };
    const status = this.started
      ? gateway.connected || !this.chat?.getAdapter("discord")
        ? "ready"
        : "degraded"
      : "starting";

    return {
      active_adapters: this.activeAdapters(),
      gateway_connected: gateway.connected,
      message: gateway.message || this.message,
      sidecar_reachable: true,
      state_backend: this.stateBackend,
      status
    };
  }

  createEventStreamResponse(request: Request): Response {
    const lastSeenId = parseLastEventId(request.headers.get("last-event-id"));
    const encoder = new TextEncoder();
    let unsubscribe: (() => void) | undefined;
    let keepAlive: NodeJS.Timeout | undefined;

    const stream = new ReadableStream<Uint8Array>({
      start: (controller) => {
        const sendEnvelope = (envelope: SidecarEventEnvelope) => {
          controller.enqueue(encoder.encode(formatSse(envelope)));
        };

        for (const envelope of this.eventBus.replaySince(lastSeenId)) {
          sendEnvelope(envelope);
        }

        unsubscribe = this.eventBus.subscribe(sendEnvelope);
        keepAlive = setInterval(() => {
          controller.enqueue(encoder.encode(": keepalive\n\n"));
        }, 5000);

        request.signal.addEventListener(
          "abort",
          () => {
            if (keepAlive) {
              clearInterval(keepAlive);
            }
            unsubscribe?.();
            try {
              controller.close();
            } catch {
              // stream already closed
            }
          },
          { once: true }
        );
      },
      cancel: () => {
        if (keepAlive) {
          clearInterval(keepAlive);
        }
        unsubscribe?.();
      }
    });

    return new Response(stream, {
      headers: {
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
        "Content-Type": "text/event-stream"
      }
    });
  }

  async handleDiscordWebhook(request: Request): Promise<Response> {
    if (!this.chat?.webhooks.discord) {
      return new Response("Discord webhook not configured", { status: 404 });
    }
    return this.chat.webhooks.discord(request, {
      waitUntil: (task) => {
        void task.catch((error) => {
          this.logger.error("Discord webhook background task failed", {
            error: String(error)
          });
        });
      }
    });
  }

  async sendMessage(payload: SendMessagePayload): Promise<SendMessageResult> {
    if (!this.chat) {
      throw new Error("Chat bridge service is not initialized");
    }

    const target = normalizeSendTarget(payload, this.config.discordGuildId);
    const adapter = this.getRequiredAdapter(target.adapterName);

    if (target.type === "thread") {
      const result = await adapter.postMessage(target.targetId, payload.text);
      return {
        adapter_name: target.adapterName,
        channel_id:
          adapter.channelIdFromThreadId?.(target.targetId) || target.targetId,
        error_message: "",
        message_id: result.id,
        success: true,
        thread_id: target.targetId
      };
    }

    if (target.type === "channel") {
      const result = adapter.postChannelMessage
        ? await adapter.postChannelMessage(target.targetId, payload.text)
        : await adapter.postMessage(target.targetId, payload.text);
      return {
        adapter_name: target.adapterName,
        channel_id: target.targetId,
        error_message: "",
        message_id: result.id,
        success: true,
        thread_id: result.threadId || target.targetId
      };
    }

    if (!adapter.openDM) {
      throw new Error(`Adapter ${target.adapterName} does not support openDM`);
    }
    const threadId = await adapter.openDM(target.targetId);
    const result = await adapter.postMessage(threadId, payload.text);
    return {
      adapter_name: target.adapterName,
      channel_id: adapter.channelIdFromThreadId?.(threadId) || threadId,
      error_message: "",
      message_id: result.id,
      success: true,
      thread_id: threadId
    };
  }

  async createThread(payload: CreateThreadPayload): Promise<CreateThreadResult> {
    if (!this.chat) {
      throw new Error("Chat bridge service is not initialized");
    }
    if (!this.stateAdapter) {
      throw new Error("State adapter is not initialized");
    }

    const normalizedTarget = normalizeSendTarget(
      {
        target: payload.parent_target,
        text: payload.initial_text
      },
      this.config.discordGuildId
    );
    if (normalizedTarget.type !== "channel") {
      throw new Error("parent_target must be a CHANNEL target");
    }

    const adapter = this.getRequiredAdapter(normalizedTarget.adapterName);
    if (normalizedTarget.adapterName !== "discord") {
      throw new Error(`Adapter ${normalizedTarget.adapterName} does not support createThread`);
    }
    const discordAdapter = adapter as DiscordAdapter;

    const initialMessage = discordAdapter.postChannelMessage
      ? await discordAdapter.postChannelMessage(normalizedTarget.targetId, payload.initial_text)
      : await discordAdapter.postMessage(normalizedTarget.targetId, payload.initial_text);

    const channelInfo = discordAdapter.decodeThreadId(normalizedTarget.targetId);
    const createdThread = await this.createDiscordThreadFromMessage(
      channelInfo.channelId,
      initialMessage.id,
      payload.thread_title
    );
    const threadId = discordAdapter.encodeThreadId({
      guildId: channelInfo.guildId,
      channelId: channelInfo.channelId,
      threadId: createdThread.id
    });

    if (payload.subscribe) {
      await this.stateAdapter.subscribe(threadId);
    }

    return {
      adapter_name: normalizedTarget.adapterName,
      channel_id: normalizedTarget.targetId,
      error_message: "",
      message_id: initialMessage.id,
      success: true,
      thread_id: threadId
    };
  }

  private activeAdapters(): string[] {
    if (!this.chat) {
      return [];
    }
    return this.config.enabledAdapters.filter((name) =>
      Boolean(this.chat?.getAdapter(name as keyof BridgeAdapterMap))
    );
  }

  private createAdapters(): BridgeAdapterMap {
    const adapters: BridgeAdapterMap = {};
    if (this.config.enabledAdapters.includes("discord")) {
      requireEnv("DISCORD_APPLICATION_ID");
      requireEnv("DISCORD_BOT_TOKEN");
      requireEnv("DISCORD_PUBLIC_KEY");
      adapters.discord = createDiscordAdapter({
        logger: this.logger.child("discord"),
        userName: this.config.botUsername
      });
    }
    return adapters;
  }

  private async createStateAdapter(): Promise<ConnectableStateAdapter> {
    if (this.config.redisUrl) {
      try {
        const redis = createRedisState({
          logger: this.logger.child("redis"),
          url: this.config.redisUrl
        });
        await redis.connect();
        this.stateBackend = "redis";
        this.message = "ready";
        return redis as ConnectableStateAdapter;
      } catch (error) {
        this.logger.warn("Redis unavailable, falling back to memory state", {
          error: String(error)
        });
        this.message = `Redis unavailable, using memory state: ${String(error)}`;
      }
    }

    const memory = createMemoryState();
    await memory.connect();
    this.stateBackend = "memory";
    return memory as ConnectableStateAdapter;
  }

  private getRequiredAdapter(name: string): Adapter {
    const adapter = this.chat?.getAdapter(name as keyof BridgeAdapterMap);
    if (!adapter) {
      throw new Error(`Adapter ${name} is not configured`);
    }
    return adapter;
  }

  private async createDiscordThreadFromMessage(
    channelId: string,
    messageId: string,
    threadTitle: string
  ): Promise<{ id: string }> {
    const botToken = process.env.DISCORD_BOT_TOKEN;
    if (!botToken) {
      throw new Error("DISCORD_BOT_TOKEN is required for thread creation");
    }

    const trimmedTitle = threadTitle.trim();
    const response = await fetch(
      `https://discord.com/api/v10/channels/${channelId}/messages/${messageId}/threads`,
      {
        method: "POST",
        headers: {
          Authorization: `Bot ${botToken}`,
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          name: trimmedTitle || `Thread ${new Date().toLocaleString()}`,
          auto_archive_duration: 1440
        })
      }
    );

    if (!response.ok) {
      const errorText = await response.text();
      throw new Error(`Failed to create Discord thread: ${response.status} ${errorText}`);
    }

    const payload = await response.json();
    return {
      id: String(payload.id || "")
    };
  }

  private registerHandlers(): void {
    if (!this.chat) {
      return;
    }
    this.chat.onNewMention(async (thread, message) => {
      if (shouldIgnoreIncomingMessage(message)) {
        return;
      }
      await thread.subscribe();
      this.eventBus.publish(normalizeIncomingMessage(thread.adapter.name, thread, message));
    });

    this.chat.onSubscribedMessage(async (thread, message) => {
      if (shouldIgnoreIncomingMessage(message)) {
        return;
      }
      this.eventBus.publish(normalizeIncomingMessage(thread.adapter.name, thread, message));
    });
  }
}

function formatSse(envelope: SidecarEventEnvelope): string {
  return `id: ${envelope.id}\ndata: ${JSON.stringify(envelope.event)}\n\n`;
}

function parseLastEventId(headerValue: string | null): number {
  if (!headerValue) {
    return 0;
  }
  const parsed = Number.parseInt(headerValue, 10);
  return Number.isFinite(parsed) ? parsed : 0;
}

function requireEnv(name: string): void {
  if (!process.env[name]) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
}
