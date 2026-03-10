import { serve } from "@hono/node-server";
import { Hono } from "hono";
import { loadConfig } from "./config.js";
import { ChatBridgeService } from "./service.js";
import type { CreateThreadPayload } from "./service.js";
import type { SendMessagePayload } from "./targets.js";

const config = loadConfig();
const bridge = new ChatBridgeService(config);
await bridge.start();

const app = new Hono();

app.get("/", (context) =>
  context.json({
    service: "ros2_chat_sidecar",
    status: bridge.health()
  })
);

app.get("/healthz", (context) => context.json(bridge.health()));

app.get("/api/v1/events", (context) =>
  bridge.createEventStreamResponse(context.req.raw)
);

app.post("/api/v1/messages", async (context) => {
  try {
    const payload = await context.req.json<SendMessagePayload>();
    const result = await bridge.sendMessage(payload);
    return context.json(result);
  } catch (error) {
    return context.json(
      {
        adapter_name: "",
        channel_id: "",
        error_message: String(error),
        message_id: "",
        success: false,
        thread_id: ""
      },
      400
    );
  }
});

app.post("/api/v1/threads", async (context) => {
  try {
    const payload = await context.req.json<CreateThreadPayload>();
    const result = await bridge.createThread(payload);
    return context.json(result);
  } catch (error) {
    return context.json(
      {
        adapter_name: "",
        channel_id: "",
        error_message: String(error),
        message_id: "",
        success: false,
        thread_id: ""
      },
      400
    );
  }
});

app.post("/webhooks/discord", async (context) =>
  bridge.handleDiscordWebhook(context.req.raw)
);

const server = serve({
  fetch: app.fetch,
  hostname: config.host,
  port: config.port
});

const shutdown = async () => {
  await bridge.stop();
  server.close();
};

process.on("SIGINT", () => {
  void shutdown().finally(() => process.exit(0));
});
process.on("SIGTERM", () => {
  void shutdown().finally(() => process.exit(0));
});
